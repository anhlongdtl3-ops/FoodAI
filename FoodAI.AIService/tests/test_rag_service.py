import json
import unittest
from unittest.mock import patch

from app.services.hybrid_search import HybridSearchResult, parse_hybrid_query
from app.services.intent_classifier import (
    Intent,
    classify_intent,
    is_nearby_query,
)
from app.services.rag_service import RAGService
from app.services.semantic_search import SemanticPlaceMatch


class FakeHybridService:
    def __init__(
        self,
        places: list[SemanticPlaceMatch],
        *,
        area_evidence_status: str | None = None,
        detected_area: str | None = None,
    ) -> None:
        self.places = places
        self.queries: list[tuple[str, int]] = []
        self.area_evidence_status = area_evidence_status
        self.detected_area = detected_area

    def search(self, query: str, top_k: int) -> HybridSearchResult:
        self.queries.append((query, top_k))
        return HybridSearchResult(
            results=self.places[:top_k],
            semantic_candidates=len(self.places),
            sql_address_matches=None,
            address_mentions=None,
            area_evidence_status=self.area_evidence_status,
            detected_area=self.detected_area,
            place_type=None,
            keywords=[],
            search_time_ms=1.0,
        )


class FakeGenerationService:
    def __init__(self, answer: str) -> None:
        self.answer = answer
        self.prompts: list[str] = []

    async def generate_answer(self, prompt: str) -> str:
        self.prompts.append(prompt)
        return self.answer


def make_place(
    *,
    place_id: int,
    name: str,
    address: str,
    category: str | None = None,
    opening_hours: str | None = None,
) -> SemanticPlaceMatch:
    return SemanticPlaceMatch(
        id=place_id,
        place_id=f"place-{place_id}",
        name=name,
        address=address,
        category=category,
        latitude=None,
        longitude=None,
        opening_hours=opening_hours,
        distance=0.1,
    )


def make_service(
    places: list[SemanticPlaceMatch],
    llm_answer: str,
) -> tuple[RAGService, FakeHybridService, FakeGenerationService]:
    hybrid_service = FakeHybridService(places)
    generation_service = FakeGenerationService(llm_answer)
    service = RAGService(
        hybrid_service=hybrid_service,
        generation_service=generation_service,
    )
    return service, hybrid_service, generation_service


class RAGAnswerGroundingTests(unittest.IsolatedAsyncioTestCase):
    def test_context_preserves_place_names_and_addresses(self) -> None:
        place = make_place(
            place_id=1,
            name="Café Số 2",
            address="85, Đường Lê Văn Hiến, Phường Đông Ngạc, Hà Nội, 11909, Việt Nam",
        )

        context = json.loads(RAGService._build_context([place]))

        self.assertEqual(context[0]["Name"], place.name)
        self.assertEqual(context[0]["Address"], place.address)

    async def test_wrong_llm_address_is_replaced_by_retrieved_address(self) -> None:
        place = make_place(
            place_id=1,
            name="Quán Cay Đức Huệ Bắc Từ Liêm",
            address="Quán Cay Đức Huệ Bắc Từ Liêm, 85, Đường Lê Văn Hiến, "
            "Phường Đông Ngạc, Hà Nội, 11909, Việt Nam",
        )
        service, _, _ = make_service(
            [place],
            "Dưới đây là gợi ý: Quán Cay Đức Huệ Bắc Từ Liêm, "
            "85, Đường Lê Văn Hinh, Hà Nội.",
        )

        result = await service.answer("Gợi ý nhà hàng ở Hà Nội.")

        self.assertIn(place.name, result.answer)
        self.assertIn(place.address, result.answer)
        self.assertNotIn("Lê Văn Hinh", result.answer)

    async def test_wrong_llm_place_name_is_not_used(self) -> None:
        place = make_place(
            place_id=1,
            name="Nhà Hàng G-Grab",
            address="57, Phố Đường Thành, Phường Hoàn Kiếm, Hà Nội",
        )
        service, _, _ = make_service(
            [place],
            "Tôi gợi ý Nhà Hàng G-Grub tại Hà Nội.",
        )

        result = await service.answer("Gợi ý nhà hàng ở Hà Nội.")

        self.assertIn(place.name, result.answer)
        self.assertNotIn("G-Grub", result.answer)

    async def test_duplicate_names_keep_their_own_addresses_and_order(self) -> None:
        first = make_place(
            place_id=1,
            name="Quán Sen",
            address="1, Phố A, Hà Nội",
            category="catering.restaurant",
            opening_hours="Mo-Su 08:00-20:00",
        )
        second = make_place(
            place_id=2,
            name="Quán Sen",
            address="2, Phố B, Hà Nội",
        )
        service, _, _ = make_service(
            [first, second],
            "Dựa trên dữ liệu hiện có, đây là một số gợi ý cho bạn.",
        )

        result = await service.answer("Gợi ý quán ăn.")

        self.assertTrue(
            result.answer.startswith(
                "Dựa trên dữ liệu hiện có, đây là một số gợi ý cho bạn."
            )
        )
        first_entry = f"- {first.name}\n  Địa chỉ: {first.address}"
        second_entry = f"- {second.name}\n  Địa chỉ: {second.address}"
        self.assertIn(first_entry, result.answer)
        self.assertIn(second_entry, result.answer)
        self.assertLess(result.answer.index(first_entry), result.answer.index(second_entry))
        self.assertIn("Loại địa điểm: catering.restaurant", result.answer)
        self.assertIn("Giờ mở cửa (theo dữ liệu): Mo-Su 08:00-20:00", result.answer)

    async def test_invalid_intro_uses_fixed_vietnamese_fallback(self) -> None:
        place = make_place(
            place_id=1,
            name="Cà Phê Ban Mê",
            address="Ngách 260/20 Đường Cầu Giấy, Hà Nội",
        )
        service, _, _ = make_service([place], "Quán này ngon và rất nổi tiếng.")

        result = await service.answer("Gợi ý quán cà phê.")

        self.assertTrue(
            result.answer.startswith(
                "Dựa trên dữ liệu hiện có, đây là một số gợi ý."
            )
        )
        self.assertIn(place.name, result.answer)

    async def test_no_results_does_not_call_generator(self) -> None:
        service, _, generation_service = make_service([], "Không dùng câu này.")

        result = await service.answer("Tìm quán ở khu vực không có dữ liệu.")

        self.assertEqual(result.retrieved_places, [])
        self.assertEqual(result.generation_time_ms, 0)
        self.assertEqual(generation_service.prompts, [])


class RAGIntentRoutingTests(unittest.IsolatedAsyncioTestCase):
    async def test_greetings_do_not_call_hybrid_search_or_ollama(self) -> None:
        for question in (
            "hello",
            "helo",
            "xin chào",
            "chào bạn",
            "xin chào bạn",
            "hi bạn",
        ):
            with self.subTest(question=question):
                self.assertEqual(classify_intent(question), Intent.GREETING)
                service, hybrid_service, generation_service = make_service(
                    [make_place(place_id=1, name="Quán A", address="Hà Nội")],
                    "Không được gọi.",
                )

                result = await service.answer(question)

                self.assertEqual(hybrid_service.queries, [])
                self.assertEqual(generation_service.prompts, [])
                self.assertEqual(result.retrieved_places, [])

    async def test_general_chat_does_not_call_hybrid_search_or_ollama(self) -> None:
        for question in ("bạn là ai?", "bạn giúp được gì?"):
            with self.subTest(question=question):
                self.assertEqual(classify_intent(question), Intent.GENERAL_CHAT)
                service, hybrid_service, generation_service = make_service(
                    [],
                    "Không.",
                )

                result = await service.answer(question)

                self.assertEqual(hybrid_service.queries, [])
                self.assertEqual(generation_service.prompts, [])
                self.assertEqual(result.retrieved_places, [])
                self.assertNotIn("Chưa tìm thấy địa điểm", result.answer)

    async def test_food_search_calls_hybrid_search_and_ollama(self) -> None:
        places = [
            make_place(
                place_id=place_id,
                name=f"Quán {place_id}",
                address=f"{place_id} Cầu Giấy, Hà Nội",
            )
            for place_id in range(1, 4)
        ]
        cases = (
            ("cho tôi 1 quán cafe ngon ở cầu giấy", 1),
            ("tìm 3 quán cafe ở Cầu Giấy", 3),
            ("tìm 5 nhà hàng ở Hà Nội", 5),
            ("tìm quán cafe ở Ba Đình", 5),
            ("tìm quán cafe gần Hồ Gươm", 5),
        )
        for question, requested_count in cases:
            with self.subTest(question=question):
                self.assertEqual(classify_intent(question), Intent.FOOD_SEARCH)
                service, hybrid_service, generation_service = make_service(
                    places,
                    "Dựa trên dữ liệu hiện có, đây là một số gợi ý.",
                )

                result = await service.answer(question)

                self.assertEqual(
                    hybrid_service.queries,
                    [(question, requested_count)],
                )
                self.assertEqual(len(generation_service.prompts), 1)
                expected_result_count = min(requested_count, len(places))
                self.assertEqual(
                    len(result.retrieved_places),
                    expected_result_count,
                )
                self.assertEqual(
                    len(json.loads(result.context_json or "[]")),
                    expected_result_count,
                )
                self.assertEqual(
                    result.answer.count("\n\n- "),
                    expected_result_count,
                )

    async def test_food_cravings_ask_for_area_without_search(self) -> None:
        cases = (
            (
                "Tôi muốn ăn kem",
                "kem",
                "Bạn muốn ăn kem ở khu vực nào? Hãy cho mình biết quận hoặc "
                "phường, mình sẽ gợi ý một vài địa điểm phù hợp nhé!",
            ),
            (
                "Tôi muốn ăn bún",
                "bún",
                "Bạn muốn ăn bún ở khu vực nào? Mình sẽ tìm một số địa điểm "
                "ăn uống phù hợp cho bạn nhé!",
            ),
            (
                "Tôi muốn uống trà sữa",
                "trà sữa",
                "Bạn muốn uống trà sữa ở khu vực nào? Mình sẽ tìm các địa "
                "điểm phù hợp nhé!",
            ),
            ("Tôi muốn ăn phở", "phở", None),
            ("Tôi muốn ăn lẩu", "lẩu", None),
            ("Tôi muốn ăn pizza", "pizza", None),
            ("Tôi muốn uống cà phê", "cà phê", None),
            ("Tôi muốn ăn mì Quảng", "mì Quảng", None),
        )
        for question, food_item, expected_answer in cases:
            with self.subTest(question=question):
                self.assertEqual(
                    classify_intent(question),
                    Intent.FOOD_CRAVING,
                )
                service, hybrid_service, generation_service = make_service(
                    [],
                    "Không được gọi.",
                )

                result = await service.answer(question)

                if expected_answer:
                    self.assertEqual(result.answer, expected_answer)
                self.assertEqual(hybrid_service.queries, [])
                self.assertEqual(generation_service.prompts, [])
                self.assertEqual(
                    result.conversation_state.food_item,
                    food_item,
                )
                self.assertEqual(
                    parse_hybrid_query(question).food_item,
                    food_item,
                )

    async def test_craving_followup_inherits_food_and_searches_area(self) -> None:
        cases = (
            ("Tôi muốn ăn kem", "Cầu Giấy", "kem", "Cầu Giấy"),
            ("Tôi muốn uống trà sữa", "Gần Hồ Gươm", "trà sữa", "Hồ Gươm"),
        )
        for first_question, followup, food_item, area in cases:
            with self.subTest(food_item=food_item, followup=followup):
                place = make_place(
                    place_id=1,
                    name="Quán phù hợp",
                    address=f"{area}, Hà Nội",
                )
                service, hybrid_service, generation_service = make_service(
                    [place],
                    "Dựa trên dữ liệu hiện có, đây là một số gợi ý.",
                )

                first_result = await service.answer(first_question)
                result = await service.answer(
                    followup,
                    first_result.conversation_state,
                )

                self.assertEqual(
                    hybrid_service.queries,
                    [
                        (
                            f"Tìm 5 địa điểm phù hợp với {food_item} ở {area}",
                            5,
                        )
                    ],
                )
                self.assertEqual(len(generation_service.prompts), 1)
                self.assertIn("chưa có thực đơn", result.answer)
                self.assertEqual(result.retrieved_places, [place])

    async def test_area_followup_phrases_use_sql_validated_location_query(self) -> None:
        cases = (
            ("Cầu Giấy", "Cầu Giấy"),
            ("Ở Cầu Giấy", "Cầu Giấy"),
            ("Quận Cầu Giấy", "Cầu Giấy"),
            ("Mình thích ăn ở Cầu Giấy", "Cầu Giấy"),
            ("Ba Đình", "Ba Đình"),
            ("Đống Đa", "Đống Đa"),
            ("Hà Đông", "Hà Đông"),
            ("Hoàn Kiếm", "Hoàn Kiếm"),
            ("Phường Dịch Vọng", "Dịch Vọng"),
        )
        for followup, expected_area in cases:
            with self.subTest(followup=followup):
                place = make_place(
                    place_id=1,
                    name="Địa điểm theo dữ liệu giả lập",
                    address=f"Phường {expected_area}, Hà Nội",
                    category="catering.restaurant",
                )
                service, hybrid_service, _ = make_service([place], "Không.")
                first_result = await service.answer("Tôi muốn ăn phở")

                with patch(
                    "app.services.rag_service.has_confirmed_area",
                    return_value=True,
                ) as area_lookup:
                    result = await service.answer(
                        followup,
                        first_result.conversation_state,
                    )

                area_lookup.assert_called_once_with(expected_area)
                self.assertEqual(hybrid_service.queries, [])
                self.assertEqual(result.retrieved_places, [])
                self.assertIn("chưa có thực đơn", result.answer)
                self.assertIsNone(result.conversation_state)

    async def test_non_area_followup_keeps_state_and_asks_again(self) -> None:
        service, hybrid_service, generation_service = make_service([], "Không.")
        first_result = await service.answer("Tôi muốn ăn 3 quán phở")
        with patch(
            "app.services.rag_service.has_confirmed_area",
            return_value=False,
        ) as area_lookup:
            result = await service.answer(
                "Hôm nay trời đẹp",
                first_result.conversation_state,
            )

        area_lookup.assert_called_once_with("Hôm nay trời đẹp")
        self.assertIn("chưa xác nhận được khu vực", result.answer)
        self.assertEqual(result.conversation_state.food_item, "phở")
        self.assertEqual(result.conversation_state.requested_count, 3)
        self.assertEqual(generation_service.prompts, [])
        self.assertEqual(hybrid_service.queries, [])

    async def test_bun_followup_does_not_use_general_restaurant_category(self) -> None:
        unrelated_place = make_place(
            place_id=1,
            name="Nhà hàng bất kỳ",
            address="Cầu Giấy, Hà Nội",
            category="catering.restaurant",
        )
        service, hybrid_service, generation_service = make_service(
            [unrelated_place],
            "Dựa trên dữ liệu hiện có, đây là một số gợi ý.",
        )
        first_result = await service.answer("Tôi muốn ăn bún")

        with patch(
            "app.services.rag_service.has_confirmed_area",
            return_value=True,
        ):
            result = await service.answer(
                "Cầu Giấy",
                first_result.conversation_state,
            )

        self.assertEqual(hybrid_service.queries, [])
        self.assertEqual(generation_service.prompts, [])
        self.assertEqual(result.retrieved_places, [])
        self.assertIn("chưa có thực đơn", result.answer)
        self.assertNotIn(unrelated_place.name, result.answer)

    async def test_unknown_followup_area_reasks_and_preserves_food_item(self) -> None:
        service, hybrid_service, generation_service = make_service([], "Không.")
        hybrid_service.area_evidence_status = "insufficient"
        hybrid_service.detected_area = "Sao Hỏa"

        first_result = await service.answer("Tôi muốn ăn kem")
        result = await service.answer(
            "Ở Sao Hỏa",
            first_result.conversation_state,
        )

        self.assertEqual(
            hybrid_service.queries,
            [("Tìm 5 địa điểm phù hợp với kem ở Sao Hỏa", 5)],
        )
        self.assertIn("chưa xác nhận được khu vực", result.answer)
        self.assertEqual(result.conversation_state.food_item, "kem")
        self.assertEqual(result.conversation_state.requested_count, 5)
        self.assertEqual(generation_service.prompts, [])

    async def test_craving_with_area_searches_and_preserves_requested_count(self) -> None:
        question = "Tôi muốn ăn kem ở Cầu Giấy"
        self.assertEqual(classify_intent(question), Intent.FOOD_CRAVING)
        service, hybrid_service, _ = make_service(
            [make_place(place_id=1, name="Tiệm kem", address="Cầu Giấy")],
            "Dựa trên dữ liệu hiện có, đây là một số gợi ý.",
        )

        await service.answer(question)

        self.assertEqual(
            hybrid_service.queries,
            [("Tìm 5 địa điểm phù hợp với kem ở Cầu Giấy", 5)],
        )
        parsed_query = parse_hybrid_query(hybrid_service.queries[0][0])
        self.assertEqual(parsed_query.food_item, "kem")
        self.assertIsNone(parsed_query.place_type)
        self.assertEqual(parsed_query.category_filter, "catering.ice_cream")

    async def test_followup_preserves_requested_count(self) -> None:
        service, hybrid_service, _ = make_service(
            [make_place(place_id=1, name="Tiệm kem", address="Cầu Giấy")],
            "Dựa trên dữ liệu hiện có, đây là một số gợi ý.",
        )

        first_result = await service.answer("Tôi muốn ăn 3 quán kem")
        result = await service.answer(
            "Ở Cầu Giấy",
            first_result.conversation_state,
        )

        self.assertEqual(
            hybrid_service.queries,
            [("Tìm 3 địa điểm phù hợp với kem ở Cầu Giấy", 3)],
        )
        self.assertEqual(len(result.retrieved_places), 1)

    async def test_nearby_food_item_requires_location_before_search(self) -> None:
        service, hybrid_service, generation_service = make_service([], "Không.")

        result = await service.answer("Tìm quán kem gần đây")

        self.assertEqual(hybrid_service.queries, [])
        self.assertEqual(generation_service.prompts, [])
        self.assertEqual(result.retrieved_places, [])
        self.assertIn("chưa nhận được vị trí hiện tại", result.answer)

    async def test_unspecified_craving_asks_which_food_without_search(self) -> None:
        service, hybrid_service, generation_service = make_service([], "Không.")

        result = await service.answer("Tôi muốn ăn gì đó")

        self.assertEqual(classify_intent("Tôi muốn ăn gì đó"), Intent.FOOD_CRAVING)
        self.assertIn("Bạn muốn ăn hoặc uống món gì?", result.answer)
        self.assertTrue(result.conversation_state.awaiting_food_item)
        self.assertEqual(hybrid_service.queries, [])
        self.assertEqual(generation_service.prompts, [])

    async def test_waiting_for_food_item_accepts_followup_then_requests_area(self) -> None:
        service, hybrid_service, generation_service = make_service([], "Không.")

        craving_result = await service.answer("Tôi muốn ăn gì đó")
        food_result = await service.answer(
            "Bún chả",
            craving_result.conversation_state,
        )

        self.assertIn(
            "ăn hoặc uống bún chả ở khu vực nào",
            food_result.answer,
        )
        self.assertEqual(food_result.conversation_state.food_item, "bún chả")
        self.assertFalse(food_result.conversation_state.awaiting_food_item)
        self.assertEqual(hybrid_service.queries, [])
        self.assertEqual(generation_service.prompts, [])

    async def test_nearby_followup_keeps_pending_food_item_and_asks_area(self) -> None:
        service, hybrid_service, generation_service = make_service([], "Không.")

        craving_result = await service.answer("Tôi muốn ăn gì đó")
        food_result = await service.answer(
            "Bún chả",
            craving_result.conversation_state,
        )
        result = await service.answer(
            "Gần đây",
            food_result.conversation_state,
        )

        self.assertIn("chưa nhận được vị trí hiện tại", result.answer)
        self.assertIn("quận hoặc phường", result.answer)
        self.assertEqual(result.conversation_state.food_item, "bún chả")
        self.assertEqual(hybrid_service.queries, [])
        self.assertEqual(generation_service.prompts, [])

    async def test_no_menu_claim_for_unverified_food_items(self) -> None:
        place = make_place(place_id=1, name="Quán A", address="Hà Nội")
        service, _, _ = make_service(
            [place],
            "Dựa trên dữ liệu hiện có, đây là một số gợi ý.",
        )

        with patch(
            "app.services.rag_service.has_confirmed_area",
            return_value=True,
        ):
            with patch(
                "app.services.rag_service.has_confirmed_area",
                return_value=True,
            ) as area_lookup:
                result = await service.answer("Tôi muốn ăn phở ở Hà Nội")

            area_lookup.assert_called_once_with("Hà Nội")
            self.assertIn("chưa có thực đơn", result.answer)
            self.assertIn("món phở", result.answer)
        self.assertNotIn(place.name, result.answer)
        self.assertEqual(service._hybrid_service.queries, [])

    async def test_generic_best_quan_asks_for_place_type_without_search(self) -> None:
        question = "cho mình 1 quán ngon nhất ở cầu giấy"
        self.assertEqual(classify_intent(question), Intent.FOOD_SEARCH)
        service, hybrid_service, generation_service = make_service(
            [make_place(place_id=1, name="Quán A", address="Cầu Giấy")],
            "Không được gọi.",
        )

        result = await service.answer(question)

        self.assertEqual(hybrid_service.queries, [])
        self.assertEqual(generation_service.prompts, [])
        self.assertEqual(result.retrieved_places, [])
        self.assertEqual(
            result.answer,
            "Bạn muốn tìm quán cà phê hay quán ăn/nhà hàng?",
        )

    async def test_ranking_queries_retrieve_but_do_not_claim_quality(self) -> None:
        places = [
            make_place(
                place_id=place_id,
                name=f"Quán {place_id}",
                address=f"Cầu Giấy, Hà Nội",
            )
            for place_id in range(1, 4)
        ]
        cases = (
            ("cho mình 1 quán cafe ngon nhất ở cầu giấy", 1, Intent.FOOD_SEARCH),
            ("tìm 3 nhà hàng tốt nhất ở Hà Nội", 3, Intent.FOOD_SEARCH),
            (
                "tìm quán cafe được đánh giá cao nhất ở Cầu Giấy",
                5,
                Intent.FOOD_INFORMATION,
            ),
        )

        for question, requested_count, expected_intent in cases:
            with self.subTest(question=question):
                self.assertEqual(classify_intent(question), expected_intent)
                service, hybrid_service, generation_service = make_service(
                    places,
                    "Dựa trên dữ liệu hiện có, đây là một số gợi ý.",
                )

                result = await service.answer(question)

                self.assertEqual(
                    hybrid_service.queries,
                    [(question, requested_count)],
                )
                self.assertEqual(len(generation_service.prompts), 1)
                self.assertEqual(
                    len(result.retrieved_places),
                    min(requested_count, len(places)),
                )
                self.assertIn("không có đánh giá", result.answer)
                self.assertIn("khẳng định xếp hạng", result.answer)
                self.assertNotIn("quán ngon nhất là", result.answer.casefold())

    async def test_quality_search_without_explicit_type_does_not_inherit_type(self) -> None:
        question = "cho mình quán ngon nhất ở Cầu Giấy"
        self.assertEqual(classify_intent(question), Intent.FOOD_SEARCH)
        service, hybrid_service, generation_service = make_service([], "Không.")

        result = await service.answer(question)

        self.assertEqual(hybrid_service.queries, [])
        self.assertEqual(generation_service.prompts, [])
        self.assertEqual(
            result.answer,
            "Bạn muốn tìm quán cà phê hay quán ăn/nhà hàng?",
        )

    async def test_food_information_uses_retrieved_data(self) -> None:
        question = "quán này có món phở không?"
        place = make_place(place_id=1, name="Quán A", address="Hà Nội")
        self.assertEqual(
            classify_intent(question),
            Intent.FOOD_INFORMATION,
        )
        service, hybrid_service, generation_service = make_service(
            [place],
            "Dựa trên dữ liệu hiện có, đây là một số gợi ý.",
        )

        result = await service.answer(question)

        self.assertEqual(hybrid_service.queries, [])
        self.assertEqual(generation_service.prompts, [])
        self.assertEqual(result.retrieved_places, [])
        self.assertIn(
            "chưa có thực đơn",
            result.answer,
        )
        self.assertNotIn("bán món phở", result.answer)

    async def test_information_questions_about_unspecified_food_attributes_search(self) -> None:
        questions = (
            "Quán nào có giá rẻ?",
            "Quán nào được đánh giá cao?",
            "Quán nào đang mở ngay bây giờ?",
        )
        place = make_place(place_id=1, name="Quán A", address="Hà Nội")

        for question in questions:
            with self.subTest(question=question):
                self.assertEqual(
                    classify_intent(question),
                    Intent.FOOD_INFORMATION,
                )
                service, hybrid_service, _ = make_service(
                    [place],
                    "Dựa trên dữ liệu hiện có, đây là một số gợi ý.",
                )

                result = await service.answer(question)

                self.assertEqual(len(hybrid_service.queries), 1)
                self.assertEqual(result.retrieved_places, [place])
                self.assertIn("không cung cấp thông tin", result.answer)

    async def test_nearby_food_search_asks_for_location_without_searching(self) -> None:
        question = "bạn tìm mình quán cafe nào gần đây được k"
        self.assertEqual(classify_intent(question), Intent.FOOD_SEARCH)
        self.assertTrue(is_nearby_query(question))
        service, hybrid_service, generation_service = make_service([], "Không.")

        result = await service.answer(question)

        self.assertEqual(hybrid_service.queries, [])
        self.assertEqual(generation_service.prompts, [])
        self.assertEqual(result.retrieved_places, [])
        self.assertIn("cung cấp khu vực", result.answer)
        self.assertIn("Vị trí của tôi", result.answer)

    async def test_out_of_scope_does_not_call_hybrid_search_or_ollama(self) -> None:
        question = "Thời tiết hôm nay thế nào?"
        self.assertEqual(classify_intent(question), Intent.OUT_OF_SCOPE)
        service, hybrid_service, generation_service = make_service([], "Không.")

        result = await service.answer(question)

        self.assertEqual(hybrid_service.queries, [])
        self.assertEqual(generation_service.prompts, [])
        self.assertEqual(result.retrieved_places, [])


if __name__ == "__main__":
    unittest.main()
