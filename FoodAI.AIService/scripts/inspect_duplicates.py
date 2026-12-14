import json
import sys

import pyodbc

from app.database.places_repository import GeoapifyPlaceRecord, iter_places
from app.services.duplicate_inspection import (
    ADDRESS_SIMILARITY_THRESHOLD,
    NEARBY_DISTANCE_METERS,
    inspect_duplicates,
)


def configure_console_encoding() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def serialize_place(place: GeoapifyPlaceRecord) -> dict[str, object]:
    return {
        "Id": place.id,
        "PlaceId": place.place_id,
        "Name": place.name,
        "Address": place.address,
        "Category": place.category,
        "Latitude": place.latitude,
        "Longitude": place.longitude,
    }


def main() -> int:
    configure_console_encoding()

    try:
        report = inspect_duplicates(iter_places())
    except RuntimeError as error:
        print(f"Không thể đọc dữ liệu: {error}")
        return 1
    except pyodbc.Error as error:
        print(
            "Không thể đọc dữ liệu từ SQL Server "
            f"({type(error).__name__}). Chuỗi kết nối đã được ẩn."
        )
        return 1

    print("=== Báo cáo kiểm tra địa điểm trùng lặp ===")
    print("Chỉ xét địa điểm Hà Nội có Name, Address và PlaceId hợp lệ.")
    print(f"Địa điểm Hà Nội: {report.hanoi_records}")
    print(f"Bản ghi đủ điều kiện: {report.eligible_records}")
    print(f"Bị loại do thiếu trường bắt buộc: {report.excluded_invalid_records}")
    print(f"Cặp trùng Name + Address: {report.exact_name_address_pairs}")
    print(
        "Trong đó Category khác nhau: "
        f"{report.exact_pairs_with_category_difference}"
    )
    print(
        "Cặp có Address tương tự và tọa độ gần: "
        f"{report.similar_address_nearby_pairs}"
    )
    print(
        "Ngưỡng địa chỉ tương tự: "
        f"{ADDRESS_SIMILARITY_THRESHOLD:.0%}; "
        f"ngưỡng khoảng cách: {NEARBY_DISTANCE_METERS:.0f} m"
    )

    if not report.candidates:
        print("Không tìm thấy cặp địa điểm nghi trùng.")
        return 0

    print("=== Các cặp nghi trùng (JSON Lines) ===")
    for candidate in report.candidates:
        print(
            json.dumps(
                {
                    "MatchType": candidate.match_type,
                    "AddressSimilarity": round(candidate.address_similarity, 4),
                    "DistanceMeters": (
                        round(candidate.distance_meters, 2)
                        if candidate.distance_meters is not None
                        else None
                    ),
                    "First": serialize_place(candidate.first),
                    "Second": serialize_place(candidate.second),
                },
                ensure_ascii=False,
            )
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
