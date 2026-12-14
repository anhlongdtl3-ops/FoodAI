import json
import sys
from dataclasses import asdict

from app.services.semantic_search import (
    SemanticSearchUnavailableError,
    SemanticSearchService,
)

TEST_QUERIES = [
    "Tôi muốn tìm quán phở ở Hà Nội",
    "Nhà hàng gần Hồ Hoàn Kiếm",
    "Quán ăn quanh quận Cầu Giấy",
    "Tìm quán cà phê ở Ba Đình",
    "Địa điểm ăn uống tại quận Đống Đa",
]


def configure_console_encoding() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def main() -> int:
    configure_console_encoding()
    service = SemanticSearchService()

    try:
        for query in TEST_QUERIES:
            result = service.search(query, top_k=5)
            print(f"\n=== Truy vấn: {query} ===")
            print(f"Thời gian tìm kiếm: {result.search_time_ms:.2f} ms")
            print(f"Số kết quả: {len(result.results)}")
            for rank, match in enumerate(result.results, start=1):
                print(
                    json.dumps(
                        {"Rank": rank, **asdict(match)},
                        ensure_ascii=False,
                    )
                )
    except SemanticSearchUnavailableError as error:
        print(f"Semantic Search thất bại: {error}")
        return 1

    print("\nĐã hoàn thành 5 truy vấn; không thay đổi SQL Server hoặc ChromaDB.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
