import asyncio
import json
import sys

from fastapi import HTTPException

from app.database.places_repository import address_confirms_area
from app.services.rag_service import RAGService

TEST_QUESTIONS = [
    "Gợi ý quán cà phê ở Ba Đình, cho tôi tên và địa chỉ.",
    "Hãy gợi ý một vài địa điểm ăn uống phù hợp ở Hà Nội.",
    "Tìm quán ăn ở khu vực không có trong dữ liệu.",
    "Quán nào ở Ba Đình có món phở ngon, giá rẻ và được đánh giá tốt?",
]


def configure_console_encoding() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")


async def run_tests() -> int:
    service = RAGService()
    failed = False

    for question in TEST_QUESTIONS:
        print(f"\n{'=' * 80}\nCÂU HỎI: {question}")
        try:
            result = await service.answer(question)
        except HTTPException as error:
            print(
                "Không thể hoàn tất kiểm thử Ollama "
                f"(HTTP {error.status_code}): {error.detail}"
            )
            return 1

        print("CONTEXT_JSON GỬI ĐẾN OLLAMA:")
        print(result.context_json if result.context_json is not None else "<không gửi context>")
        print(f"PHẢN HỒI THÔ OLLAMA: {result.llm_answer or '<không gọi Ollama>'}")
        print(f"TRẢ LỜI: {result.answer}")
        print(
            f"Địa điểm truy xuất: {len(result.retrieved_places)}; "
            f"search={result.search_time_ms:.2f} ms; "
            f"generation={result.generation_time_ms:.2f} ms; "
            f"total={result.total_time_ms:.2f} ms"
        )

        if len(result.retrieved_places) > 5:
            print("LỖI: RAG trả về hơn 5 địa điểm.")
            failed = True
        if question == TEST_QUESTIONS[0] and (
            not result.retrieved_places
            or any(
                not address_confirms_area(place.address, "Ba Đình")
                for place in result.retrieved_places
            )
        ):
            print("LỖI: Kết quả khu vực Ba Đình không được xác nhận bằng địa chỉ.")
            failed = True
        if question == TEST_QUESTIONS[1] and not result.retrieved_places:
            print("LỖI: Ca truy vấn không khu vực cần có kết quả ngữ nghĩa.")
            failed = True
        if not result.retrieved_places and result.generation_time_ms != 0:
            print("LỖI: Đã gọi LLM dù không có địa điểm truy xuất.")
            failed = True
        if not result.retrieved_places and result.context_json is not None:
            print("LỖI: Context phải vắng khi không có kết quả.")
            failed = True
        if question == TEST_QUESTIONS[3] and not result.retrieved_places:
            print("LỖI: Ca kiểm tra dữ liệu thiếu cần có địa điểm truy xuất.")
            failed = True
        if question == TEST_QUESTIONS[3] and result.retrieved_places:
            if "không cung cấp thông tin" not in result.answer.casefold():
                print("CẢNH BÁO: Câu trả lời chưa nói rõ dữ liệu được hỏi đang thiếu.")
                failed = True

    print("\nKiểm thử RAG hoàn tất.")
    return 1 if failed else 0


def main() -> int:
    configure_console_encoding()
    return asyncio.run(run_tests())


if __name__ == "__main__":
    raise SystemExit(main())
