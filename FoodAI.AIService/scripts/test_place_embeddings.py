import math
import sys
from time import perf_counter

import pyodbc

from app.config.settings import settings
from app.database.places_repository import iter_places
from app.embeddings.place_documents import prepare_place_documents
from app.embeddings.service import EmbeddingService
from app.services.duplicate_decisions import (
    DuplicateDecisionValidationError,
    load_duplicate_decisions,
)

BATCH_SIZE = 64


def configure_console_encoding() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def main() -> int:
    configure_console_encoding()

    try:
        decisions = load_duplicate_decisions()
        preparation = prepare_place_documents(iter_places(), decisions)
    except (FileNotFoundError, DuplicateDecisionValidationError) as error:
        print(f"Không thể đọc dữ liệu chuẩn bị: {error}")
        return 1
    except RuntimeError as error:
        print(f"Không thể chuẩn bị tài liệu: {error}")
        return 1
    except pyodbc.Error as error:
        print(
            "Không thể đọc dữ liệu từ SQL Server "
            f"({type(error).__name__}). Chuỗi kết nối đã được ẩn."
        )
        return 1

    documents = preparation.documents
    print(f"Model: {settings.embedding_model}")
    print(f"Số tài liệu đầu vào: {len(documents)}")
    print(
        "Quyết định trùng lặp: "
        f"{preparation.decision_status_counts or 'không có'}; "
        "không gộp bản ghi."
    )

    if not documents:
        print("Không có tài liệu hợp lệ để tạo embedding.")
        return 1

    service = EmbeddingService()
    model_load_start = perf_counter()
    try:
        service.load_model()
    except (OSError, RuntimeError, ImportError) as error:
        elapsed = perf_counter() - model_load_start
        print(
            f"Tải model thất bại sau {elapsed:.2f} giây "
            f"({type(error).__name__})."
        )
        return 1
    model_load_seconds = perf_counter() - model_load_start

    embedding_start = perf_counter()
    vectors: list[list[float]] = []
    try:
        for start in range(0, len(documents), BATCH_SIZE):
            texts = [
                document.content
                for document in documents[start : start + BATCH_SIZE]
            ]
            batch_vectors = service.encode(texts, batch_size=BATCH_SIZE)
            if batch_vectors and isinstance(batch_vectors[0], float):
                raise RuntimeError("Batch encoding returned a single vector.")
            vectors.extend(batch_vectors)
    except (OSError, RuntimeError, ValueError) as error:
        elapsed = perf_counter() - embedding_start
        print(
            f"Tạo embedding thất bại sau {elapsed:.2f} giây "
            f"({type(error).__name__})."
        )
        return 1
    embedding_seconds = perf_counter() - embedding_start

    dimensions = {len(vector) for vector in vectors}
    vector_dimension = next(iter(dimensions)) if len(dimensions) == 1 else None
    non_finite_vector_count = sum(
        any(not math.isfinite(value) for value in vector)
        for vector in vectors
    )
    empty_vector_count = sum(not vector for vector in vectors)

    checks_passed = (
        len(vectors) == len(documents)
        and vector_dimension is not None
        and vector_dimension > 0
        and non_finite_vector_count == 0
        and empty_vector_count == 0
    )

    print("=== Kiểm tra embedding trong bộ nhớ ===")
    print(f"Tổng số tài liệu: {len(documents)}")
    print(f"Số vector tạo thành: {len(vectors)}")
    print(f"Chiều vector: {vector_dimension or 'không đồng nhất/không có'}")
    print(f"Số vector có NaN/Inf: {non_finite_vector_count}")
    print(f"Số vector rỗng: {empty_vector_count}")
    print(f"Thời gian tải model: {model_load_seconds:.2f} giây")
    print(f"Thời gian tạo embedding: {embedding_seconds:.2f} giây")
    print(f"Kết quả kiểm tra: {'ĐẠT' if checks_passed else 'KHÔNG ĐẠT'}")
    print("Vector chỉ tồn tại trong bộ nhớ; không ghi ChromaDB.")

    return 0 if checks_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
