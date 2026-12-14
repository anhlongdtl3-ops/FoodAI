import sys

from app.services.hybrid_search import (
    HybridSearchService,
    HybridSearchUnavailableError,
)
from app.database.places_repository import address_confirms_area
from app.services.semantic_search import semantic_search_service

TEST_CASES = [
    ("Quán cà phê ở Ba Đình", "Ba Đình", "confirmed"),
    ("Quán ăn ở Cầu Giấy", "Cầu Giấy", "confirmed"),
    ("Nhà hàng ở Hồ Hoàn Kiếm", "Hồ Hoàn Kiếm", "insufficient"),
    ("Địa điểm ăn uống ở Đống Đa", "Đống Đa", "confirmed"),
    ("Tìm quán cà phê không nêu khu vực", None, None),
    (
        "Quán ăn ở khu vực không có trong dữ liệu",
        "không có trong dữ liệu",
        "insufficient",
    ),
]


def configure_console_encoding() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def main() -> int:
    configure_console_encoding()
    service = HybridSearchService()
    failures: list[str] = []

    try:
        for query, expected_area, expected_evidence in TEST_CASES:
            result = service.search(query, top_k=5)
            print(f"\n=== Truy vấn: {query} ===")
            print(f"Khu vực nhận diện: {result.detected_area or 'không có'}")
            print(f"Loại địa điểm: {result.place_type or 'không nhận diện'}")
            print(f"Từ khóa: {result.keywords}")
            print(f"Địa chỉ SQL khớp: {result.sql_address_matches}")
            print(f"Địa chỉ chỉ nhắc đến khu vực: {result.address_mentions}")
            print(f"Bằng chứng địa chỉ: {result.area_evidence_status or 'không áp dụng'}")
            print(f"Ứng viên ngữ nghĩa: {result.semantic_candidates}")
            print(f"Thời gian: {result.search_time_ms:.2f} ms")
            print(f"Số kết quả: {len(result.results)}")

            if expected_area is None:
                semantic_result = semantic_search_service.search(query, top_k=5)
                if [item.id for item in result.results] != [
                    item.id for item in semantic_result.results
                ]:
                    failures.append(f"No-area fallback changed for query: {query}")
            elif (
                result.detected_area is None
                or result.detected_area.casefold() != expected_area.casefold()
            ):
                failures.append(f"Wrong area parsed for query: {query}")

            if expected_evidence is not None and (
                result.area_evidence_status != expected_evidence
            ):
                failures.append(f"Wrong address evidence for query: {query}")
            if expected_evidence == "confirmed" and not result.results:
                failures.append(
                    f"Expected results for verified area {expected_area}."
                )
            if expected_evidence == "insufficient" and result.results:
                failures.append(
                    f"Unverified area {expected_area} unexpectedly returned results."
                )

            for match in result.results:
                print(
                    f"  Id={match.id} | {match.name} | {match.address} "
                    f"| distance={match.distance:.4f}"
                )
                if expected_area is not None and not address_confirms_area(
                    match.address,
                    expected_area,
                ):
                    failures.append(
                        f"Result address does not confirm requested area "
                        f"'{expected_area}': Id={match.id}"
                    )
    except HybridSearchUnavailableError as error:
        print(f"Hybrid Search thất bại: {error}")
        return 1

    if failures:
        print("\nKIỂM TRA THẤT BẠI:")
        for failure in failures:
            print(f"- {failure}")
        return 1

    print("\nTất cả trường hợp Hybrid Search đã đạt kiểm tra địa chỉ.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
