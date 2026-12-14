import json
import re
from dataclasses import dataclass, replace
from time import perf_counter

from starlette.concurrency import run_in_threadpool

from app.services.hybrid_search import (
    HybridSearchResult,
    HybridSearchService,
    has_confirmed_area,
    hybrid_search_service,
    parse_hybrid_query,
)
from app.services.intent_classifier import (
    Intent,
    classify_intent,
    extract_food_item,
    is_nearby_query,
)
from app.services.ollama_service import OllamaService, ollama_service
from app.services.semantic_search import SemanticPlaceMatch

SAFE_INTRO_PATTERN = re.compile(
    r"^(?:dựa trên dữ liệu hiện có,\s*)?"
    r"(?:dưới đây là|đây là)\s+"
    r"(?:(?:một số|các)\s+)?"
    r"(?:gợi ý|địa điểm được truy xuất)"
    r"(?:\s+cho bạn)?[.!:]?$",
    re.IGNORECASE,
)
DEFAULT_INTRO = "Dựa trên dữ liệu hiện có, đây là một số gợi ý."
GENERIC_PLACE_PATTERN = re.compile(r"\bquán\b", re.IGNORECASE)
RANKING_CRITERION_LABELS = {
    "taste": "ngon nhất",
    "quality": "tốt nhất/chất lượng nhất",
    "popularity": "nổi tiếng nhất/được yêu thích nhất",
    "rating": "được đánh giá cao nhất",
    "worth_trying": "đáng thử nhất",
}
FOOD_ITEM_AREA_PROMPTS = {
    "kem": (
        "Bạn muốn ăn kem ở khu vực nào? Hãy cho mình biết quận hoặc phường, "
        "mình sẽ gợi ý một vài địa điểm phù hợp nhé!"
    ),
    "bún": (
        "Bạn muốn ăn bún ở khu vực nào? Mình sẽ tìm một số địa điểm ăn uống "
        "phù hợp cho bạn nhé!"
    ),
    "trà sữa": (
        "Bạn muốn uống trà sữa ở khu vực nào? Mình sẽ tìm các địa điểm "
        "phù hợp nhé!"
    ),
}


@dataclass(frozen=True)
class RAGChatResult:
    question: str
    answer: str
    retrieved_places: list[SemanticPlaceMatch]
    search_time_ms: float
    generation_time_ms: float
    total_time_ms: float
    context_json: str | None
    llm_answer: str | None
    conversation_state: "RAGConversationState | None" = None


@dataclass(frozen=True)
class RAGConversationState:
    food_item: str | None = None
    requested_count: int = 5
    awaiting_food_item: bool = False


class RAGService:
    def __init__(
        self,
        hybrid_service: HybridSearchService | None = None,
        generation_service: OllamaService | None = None,
    ) -> None:
        self._hybrid_service = hybrid_service or hybrid_search_service
        self._generation_service = generation_service or ollama_service

    @staticmethod
    def _build_context(places: list[SemanticPlaceMatch]) -> str:
        records = [
            {
                "Id": place.id,
                "Name": place.name,
                "Address": place.address,
                "Category": place.category,
                "OpeningHours": place.opening_hours,
            }
            for place in places
        ]
        return json.dumps(records, ensure_ascii=False)

    @staticmethod
    def _build_prompt(question: str, context_json: str) -> str:
        return f"""Bạn là chatbot tư vấn địa điểm ăn uống FoodAI. Hãy trả lời bằng tiếng Việt.

QUY TẮC BẮT BUỘC:
- Chỉ tạo một câu dẫn ngắn bằng tiếng Việt, không quá 120 ký tự.
- Không đưa tên, địa chỉ, loại hoặc giờ mở cửa vào câu dẫn.
- Không thêm số liệu hay thông tin cụ thể về địa điểm.
- Không liệt kê, đề xuất hoặc nhắc đến một địa điểm cụ thể.
- Không trả lời thay cho phần danh sách địa điểm do ứng dụng tạo.
- Chỉ dùng một trong các mẫu sau:
  “Dựa trên dữ liệu hiện có, đây là một số gợi ý.”
  “Dưới đây là các địa điểm được truy xuất.”
- Nếu không thể tuân thủ, hãy dùng mẫu đầu tiên.

CONTEXT_JSON:
{context_json}

CÂU HỎI:
{question}

Trả lời ngắn gọn, nêu rõ giới hạn dữ liệu khi cần."""

    @staticmethod
    def _no_results_answer(result: HybridSearchResult) -> str:
        if result.area_evidence_status == "insufficient":
            area = result.detected_area or "khu vực được yêu cầu"
            if result.address_mentions:
                return (
                    f"Dữ liệu có nhắc đến “{area}”, nhưng địa chỉ chưa đủ "
                    "bằng chứng để xác nhận đây là khu vực của địa điểm. "
                    "Vì vậy, hiện chưa thể gợi ý địa điểm phù hợp."
                )
            return (
                f"Chưa tìm thấy địa chỉ xác nhận khu vực “{area}” "
                "trong dữ liệu hiện có."
            )
        return "Chưa tìm thấy địa điểm phù hợp trong dữ liệu hiện có."

    @staticmethod
    def _unavailable_topics(question: str) -> list[str]:
        normalized_question = question.casefold()
        topics: list[str] = []
        patterns = (
            (
                "thực đơn hoặc món ăn",
                ("món", "thực đơn", "menu", "phở", "bún chả"),
            ),
            (
                "giá tiền",
                ("giá tiền", "giá cả", "bao nhiêu tiền", "rẻ", "đắt", "mắc"),
            ),
            ("đánh giá", ("đánh giá", "review", "rating", "mấy sao")),
            (
                "tình trạng mở cửa hiện tại",
                ("đang mở", "còn mở", "mở cửa bây giờ"),
            ),
            (
                "khoảng cách địa lý",
                ("khoảng cách", "bao xa", "gần nhất", "thời gian di chuyển"),
            ),
        )
        for topic, phrases in patterns:
            if any(phrase in normalized_question for phrase in phrases):
                topics.append(topic)
        return topics

    @staticmethod
    def _validated_intro(
        llm_answer: str,
        places: list[SemanticPlaceMatch],
    ) -> str | None:
        candidate = " ".join(llm_answer.split())
        if (
            not candidate
            or len(candidate) > 240
            or not SAFE_INTRO_PATTERN.fullmatch(candidate)
        ):
            return None

        normalized_candidate = candidate.casefold()
        if any(
            place.name.casefold() in normalized_candidate
            or place.address.casefold() in normalized_candidate
            for place in places
        ):
            return None
        return candidate

    @staticmethod
    def _format_places(places: list[SemanticPlaceMatch]) -> str:
        formatted_places = []
        for place in places:
            fields = [
                f"- {place.name}",
                f"  Địa chỉ: {place.address}",
            ]
            if place.category:
                fields.append(f"  Loại địa điểm: {place.category}")
            if place.opening_hours:
                fields.append(
                    f"  Giờ mở cửa (theo dữ liệu): {place.opening_hours}"
                )
            formatted_places.append("\n".join(fields))
        return "\n\n".join(formatted_places)

    @staticmethod
    def _grounded_answer(
        question: str,
        places: list[SemanticPlaceMatch],
        llm_answer: str,
        food_item: str | None = None,
    ) -> str:
        unavailable_topics = RAGService._unavailable_topics(question)
        ranking_criterion = parse_hybrid_query(question).ranking_criterion
        if ranking_criterion:
            criterion_label = RANKING_CRITERION_LABELS[ranking_criterion]
            introduction = (
                "Dữ liệu hiện có không có đánh giá hoặc thông tin chất lượng "
                f"để xác nhận tiêu chí “{criterion_label}”. Đây là gợi ý dựa "
                "trên địa điểm được truy xuất, không phải khẳng định xếp hạng."
            )
            if unavailable_topics:
                introduction += (
                    " Dữ liệu cũng không cung cấp thông tin về "
                    f"{', '.join(unavailable_topics)}."
                )
            heading = "Địa điểm phù hợp theo dữ liệu:"
        elif unavailable_topics:
            introduction = (
                "Dữ liệu hiện có không cung cấp thông tin về "
                f"{', '.join(unavailable_topics)}, nên mình không thể xác nhận "
                "phần đó của câu hỏi."
            )
            heading = "Các địa điểm truy xuất theo dữ liệu:"
        else:
            introduction = (
                RAGService._validated_intro(llm_answer, places) or DEFAULT_INTRO
            )
            heading = None

        sections = [introduction]
        if heading:
            sections.append(heading)
        sections.append(RAGService._format_places(places))
        answer = "\n\n".join(sections)
        if food_item:
            answer = (
                "Lưu ý: Category chỉ phản ánh loại địa điểm; dữ liệu hiện tại "
                f"chưa có thực đơn để xác minh có món {food_item} tại đây. "
                "Các địa điểm bên dưới chỉ thuộc nhóm phù hợp, không xác nhận "
                "thực đơn có món này.\n\n"
                f"{answer}"
            )
        return answer

    async def answer(
        self,
        question: str,
        conversation_state: RAGConversationState | None = None,
    ) -> RAGChatResult:
        normalized_question = question.strip()
        if not normalized_question:
            raise ValueError("Question must not be blank.")

        started_at = perf_counter()
        intent = classify_intent(normalized_question)

        parsed_query = parse_hybrid_query(normalized_question)
        received_food_item = False
        if conversation_state and conversation_state.awaiting_food_item:
            supplied_food_item = extract_food_item(normalized_question)
            if supplied_food_item:
                received_food_item = True
                conversation_state = replace(
                    conversation_state,
                    food_item=supplied_food_item,
                    awaiting_food_item=False,
                )
                intent = Intent.FOOD_CRAVING
            else:
                return self._clarification_result(
                    normalized_question,
                    "Bạn muốn ăn hoặc uống món gì? Hãy cho mình biết món cụ thể "
                    "để mình tìm địa điểm phù hợp nhé!",
                    replace(conversation_state, food_item=None),
                    started_at,
                )

        if conversation_state and conversation_state.food_item:
            if received_food_item and parsed_query.area is None:
                return self._clarification_result(
                    normalized_question,
                    self._food_item_area_prompt(conversation_state.food_item),
                    conversation_state,
                    started_at,
                )
            if is_nearby_query(normalized_question):
                return self._clarification_result(
                    normalized_question,
                    "Mình chưa nhận được vị trí hiện tại trong ChatFood. "
                    "Bạn hãy cho mình biết quận hoặc phường để tìm địa điểm "
                    "phù hợp nhé!",
                    conversation_state,
                    started_at,
                )
            area = parsed_query.area or normalized_question.strip(
                " \t\r\n.,!?;:"
            )
            normalized_question_for_search = self._food_search_query(
                conversation_state.food_item,
                area,
                conversation_state.requested_count,
            )
            return await self._search_and_answer(
                normalized_question,
                normalized_question_for_search,
                conversation_state.food_item,
                conversation_state.requested_count,
                started_at,
                conversation_state,
            )

        if intent == Intent.FOOD_CRAVING:
            food_item = parsed_query.food_item
            if food_item is None:
                return self._clarification_result(
                    normalized_question,
                    "Bạn muốn ăn hoặc uống món gì? Hãy cho mình biết món cụ thể "
                    "để mình tìm địa điểm phù hợp nhé!",
                    RAGConversationState(awaiting_food_item=True),
                    started_at,
                )
            requested_count = parsed_query.requested_count
            if parsed_query.area is None:
                return self._clarification_result(
                    normalized_question,
                    self._food_item_area_prompt(food_item),
                    RAGConversationState(
                        food_item=food_item,
                        requested_count=requested_count,
                    ),
                    started_at,
                )
            search_query = self._food_search_query(
                food_item,
                parsed_query.area,
                requested_count,
            )
            return await self._search_and_answer(
                normalized_question,
                search_query,
                food_item,
                requested_count,
                started_at,
                RAGConversationState(
                    food_item=food_item,
                    requested_count=requested_count,
                ),
            )

        if intent in {
            Intent.GREETING,
            Intent.GENERAL_CHAT,
            Intent.OUT_OF_SCOPE,
        }:
            answers = {
                Intent.GREETING: (
                    "Chào bạn! Mình có thể giúp tìm nhà hàng, quán cà phê "
                    "và thông tin địa điểm ăn uống."
                ),
                Intent.GENERAL_CHAT: (
                    "Mình là FoodAI, trợ lý giúp bạn tìm kiếm địa điểm ăn "
                    "uống và xem thông tin có trong dữ liệu."
                ),
                Intent.OUT_OF_SCOPE: (
                    "Mình tập trung hỗ trợ tìm kiếm và thông tin về địa điểm "
                    "ăn uống. Bạn muốn tìm nhà hàng hoặc quán cà phê nào?"
                ),
            }
            return RAGChatResult(
                question=normalized_question,
                answer=answers[intent],
                retrieved_places=[],
                search_time_ms=0,
                generation_time_ms=0,
                total_time_ms=(perf_counter() - started_at) * 1000,
                context_json=None,
                llm_answer=None,
            )

        if intent == Intent.FOOD_SEARCH and is_nearby_query(normalized_question):
            return RAGChatResult(
                question=normalized_question,
                answer=(
                    "Mình chưa nhận được vị trí hiện tại trong ChatFood. "
                    "Bạn có thể cung cấp khu vực (ví dụ Ba Đình, Hà Nội), "
                    "hoặc mở mục Địa chỉ và bật “Vị trí của tôi” để lọc "
                    "địa điểm quanh bạn."
                ),
                retrieved_places=[],
                search_time_ms=0,
                generation_time_ms=0,
                total_time_ms=(perf_counter() - started_at) * 1000,
                context_json=None,
                llm_answer=None,
            )

        if (
            intent == Intent.FOOD_SEARCH
            and parsed_query.food_item is not None
            and parsed_query.area is None
        ):
            return self._clarification_result(
                normalized_question,
                self._food_item_area_prompt(parsed_query.food_item),
                RAGConversationState(
                    food_item=parsed_query.food_item,
                    requested_count=parsed_query.requested_count,
                ),
                started_at,
            )

        if (
            intent == Intent.FOOD_SEARCH
            and parsed_query.place_type is None
            and parsed_query.food_item is None
            and GENERIC_PLACE_PATTERN.search(normalized_question)
        ):
            return RAGChatResult(
                question=normalized_question,
                answer="Bạn muốn tìm quán cà phê hay quán ăn/nhà hàng?",
                retrieved_places=[],
                search_time_ms=0,
                generation_time_ms=0,
                total_time_ms=(perf_counter() - started_at) * 1000,
                context_json=None,
                llm_answer=None,
            )

        requested_count = parsed_query.requested_count
        return await self._search_and_answer(
            normalized_question,
            normalized_question,
            parsed_query.food_item,
            requested_count,
            started_at,
            (
                RAGConversationState(
                    food_item=parsed_query.food_item,
                    requested_count=requested_count,
                )
                if parsed_query.food_item
                else None
            ),
        )

    @staticmethod
    def _food_item_area_prompt(food_item: str) -> str:
        return FOOD_ITEM_AREA_PROMPTS.get(
            food_item,
            f"Bạn muốn ăn hoặc uống {food_item} ở khu vực nào? Hãy cho mình "
            "biết quận hoặc phường để mình tìm địa điểm phù hợp nhé!",
        )

    @staticmethod
    def _food_search_query(
        food_item: str,
        area: str,
        requested_count: int,
    ) -> str:
        return (
            f"Tìm {requested_count} địa điểm phù hợp với {food_item} ở {area}"
        )

    @staticmethod
    def _clarification_result(
        question: str,
        answer: str,
        conversation_state: RAGConversationState | None,
        started_at: float,
    ) -> RAGChatResult:
        return RAGChatResult(
            question=question,
            answer=answer,
            retrieved_places=[],
            search_time_ms=0,
            generation_time_ms=0,
            total_time_ms=(perf_counter() - started_at) * 1000,
            context_json=None,
            llm_answer=None,
            conversation_state=conversation_state,
        )

    async def _search_and_answer(
        self,
        question: str,
        search_query: str,
        food_item: str | None,
        requested_count: int,
        started_at: float,
        conversation_state: RAGConversationState | None = None,
    ) -> RAGChatResult:
        parsed_query = parse_hybrid_query(search_query)
        if food_item and parsed_query.category_filter is None:
            if parsed_query.area:
                area_confirmed = await run_in_threadpool(
                    has_confirmed_area,
                    parsed_query.area,
                )
                if not area_confirmed:
                    state = conversation_state or RAGConversationState(
                        food_item=food_item,
                        requested_count=requested_count,
                    )
                    return self._clarification_result(
                        question,
                        f"Mình chưa xác nhận được khu vực "
                        f"“{parsed_query.area}”. Bạn hãy cho mình biết quận "
                        "hoặc phường để tìm địa điểm phù hợp nhé!",
                        state,
                        started_at,
                    )

            return self._clarification_result(
                question,
                "Dữ liệu hiện tại chưa có thực đơn hoặc bộ lọc danh mục phù hợp "
                f"để xác minh thông tin về món {food_item}. Mình không thể "
                "gợi ý địa điểm chỉ dựa trên tên hoặc độ tương đồng ngữ nghĩa.",
                None,
                started_at,
            )

        hybrid_result = await run_in_threadpool(
            self._hybrid_service.search,
            search_query,
            requested_count,
        )

        if not hybrid_result.results:
            if (
                conversation_state
                and hybrid_result.area_evidence_status == "insufficient"
            ):
                area = hybrid_result.detected_area or "khu vực này"
                return self._clarification_result(
                    question,
                    f"Mình chưa xác nhận được khu vực “{area}”. Bạn hãy cho "
                    "mình biết quận hoặc phường để tìm địa điểm phù hợp nhé!",
                    conversation_state,
                    started_at,
                )
            return RAGChatResult(
                question=question,
                answer=self._no_results_answer(hybrid_result),
                retrieved_places=[],
                search_time_ms=hybrid_result.search_time_ms,
                generation_time_ms=0,
                total_time_ms=(perf_counter() - started_at) * 1000,
                context_json=None,
                llm_answer=None,
            )

        retrieved_places = hybrid_result.results[:requested_count]
        context_json = self._build_context(retrieved_places)
        prompt = self._build_prompt(search_query, context_json)
        generation_started_at = perf_counter()
        llm_answer = await self._generation_service.generate_answer(prompt)
        generation_time_ms = (perf_counter() - generation_started_at) * 1000

        return RAGChatResult(
            question=question,
            answer=self._grounded_answer(
                search_query,
                retrieved_places,
                llm_answer,
                food_item,
            ),
            retrieved_places=retrieved_places,
            search_time_ms=hybrid_result.search_time_ms,
            generation_time_ms=generation_time_ms,
            total_time_ms=(perf_counter() - started_at) * 1000,
            context_json=context_json,
            llm_answer=llm_answer,
        )


rag_service = RAGService()
