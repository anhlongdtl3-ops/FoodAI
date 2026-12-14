import json
import sys

import pyodbc

from app.database.places_repository import iter_places
from app.services.places_inspection import inspect_places


def configure_console_encoding() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def main() -> int:
    configure_console_encoding()

    try:
        report = inspect_places(iter_places())
    except RuntimeError as error:
        print(f"Không thể đọc dữ liệu: {error}")
        return 1
    except pyodbc.Error as error:
        print(
            "Không thể đọc dữ liệu từ SQL Server "
            f"({type(error).__name__}). Chuỗi kết nối đã được ẩn."
        )
        return 1

    print("=== Thống kê dbo.GeoapifyPlaces ===")
    print(f"Tổng số bản ghi: {report.total_records}")
    print(f"Thiếu Name: {report.missing_name}")
    print(f"Thiếu Address: {report.missing_address}")
    print(f"Thiếu Category: {report.missing_category}")
    print(f"Thuộc Hà Nội: {report.hanoi_records}")
    print(f"Ngoài Hà Nội: {report.outside_hanoi_records}")
    print(f"Không xác định khu vực (thiếu Address): {report.unknown_location_records}")
    print(f"Thiếu PlaceId: {report.missing_place_id}")
    print(f"Name và Address hợp lệ: {report.valid_name_and_address}")
    print(f"Số PlaceId bị trùng: {len(report.duplicate_place_ids)}")

    if report.duplicate_place_ids:
        print("PlaceId bị trùng:")
        for place_id, count in sorted(report.duplicate_place_ids.items()):
            print(f"  {place_id}: {count} bản ghi")

    print("=== Mẫu bản ghi có Name và Address hợp lệ (tối đa 10) ===")
    for place in report.valid_samples:
        print(
            json.dumps(
                {
                    "Id": place.id,
                    "PlaceId": place.place_id,
                    "Name": place.name,
                    "Address": place.address,
                    "Category": place.category,
                    "Latitude": place.latitude,
                    "Longitude": place.longitude,
                    "OpeningHours": place.opening_hours,
                },
                ensure_ascii=False,
            )
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
