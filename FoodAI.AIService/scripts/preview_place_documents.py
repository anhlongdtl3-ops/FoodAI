import json
import sys

import pyodbc

from app.database.places_repository import iter_places
from app.embeddings.place_documents import prepare_place_documents
from app.services.duplicate_decisions import (
    DuplicateDecisionValidationError,
    load_duplicate_decisions,
)

PREVIEW_LIMIT = 10


def configure_console_encoding() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def main() -> int:
    configure_console_encoding()

    try:
        decisions = load_duplicate_decisions()
        report = prepare_place_documents(iter_places(), decisions)
    except (FileNotFoundError, DuplicateDecisionValidationError) as error:
        print(f"Không thể đọc file quyết định trùng lặp: {error}")
        return 1
    except RuntimeError as error:
        print(f"Không thể chuẩn bị dữ liệu: {error}")
        return 1
    except pyodbc.Error as error:
        print(
            "Không thể đọc dữ liệu từ SQL Server "
            f"({type(error).__name__}). Chuỗi kết nối đã được ẩn."
        )
        return 1

    print("=== Thống kê dữ liệu đầu vào Embedding (preview) ===")
    print(f"Tổng số bản ghi đọc từ SQL Server: {report.total_input_records}")
    print(f"Bản ghi thuộc Hà Nội: {report.hanoi_records}")
    print(f"Bị loại do ngoài Hà Nội: {report.excluded_non_hanoi}")
    print(
        "Bị loại do không xác định khu vực (thiếu Address): "
        f"{report.unknown_location_records}"
    )
    print(
        "Bị loại do thiếu Name/Address/PlaceId: "
        f"{report.excluded_missing_required_fields}"
    )
    print(f"  Thiếu Name trong Hà Nội: {report.missing_name_in_hanoi}")
    print(f"  Thiếu Address toàn bộ dữ liệu: {report.missing_address_records}")
    print(f"  Thiếu PlaceId trong Hà Nội: {report.missing_place_id_in_hanoi}")
    print(f"Số tài liệu đầu vào hợp lệ: {len(report.documents)}")
    print(f"Tài liệu thiếu Category (tùy chọn): {report.documents_missing_category}")
    print(
        "Tài liệu thiếu OpeningHours (tùy chọn): "
        f"{report.documents_missing_opening_hours}"
    )
    print(
        "Quyết định cặp địa điểm: "
        f"{report.decision_status_counts or 'không có'}"
    )
    print("Các cặp chưa xác định được giữ thành tài liệu riêng; không gộp.")
    print("Chỉ xem trước nội dung; không tải model, tạo vector hoặc ghi ChromaDB.")

    print(f"=== Xem trước tối đa {PREVIEW_LIMIT} tài liệu ===")
    for document in report.documents[:PREVIEW_LIMIT]:
        print(
            json.dumps(
                {
                    "DocumentId": document.document_id,
                    "Content": document.content,
                    "Metadata": document.metadata,
                },
                ensure_ascii=False,
            )
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
