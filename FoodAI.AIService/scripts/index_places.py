import math
import sys
import time
from dataclasses import dataclass

import pyodbc
from chromadb.api.models.Collection import Collection
from chromadb.errors import ChromaError

from app.config.settings import settings
from app.database.places_repository import iter_places
from app.embeddings.place_documents import PlaceDocument, prepare_place_documents
from app.embeddings.service import EmbeddingService
from app.services.duplicate_decisions import (
    DuplicateDecisionValidationError,
    load_duplicate_decisions,
)
from app.vector_store.chroma_store import (
    get_places_collection,
    upsert_place_embeddings,
)

UPSERT_BATCH_SIZE = 128
VERIFY_BATCH_SIZE = 128
EMBEDDING_BATCH_SIZE = 64
REQUIRED_METADATA_FIELDS = {
    "Id",
    "PlaceId",
    "Name",
    "Address",
    "Category",
    "Latitude",
    "Longitude",
    "OpeningHours",
}


@dataclass(frozen=True)
class CollectionVerification:
    total_records: int
    unique_ids: int
    dimensions: set[int]
    expected_dimension: int
    missing_documents: int
    incomplete_metadata: int
    missing_vectors: int
    non_finite_vectors: int
    source_ids_found: int

    @property
    def passed(self) -> bool:
        return (
            self.total_records == self.unique_ids
            and self.missing_documents == 0
            and self.incomplete_metadata == 0
            and self.missing_vectors == 0
            and self.non_finite_vectors == 0
            and self.dimensions == {self.expected_dimension}
            and self.source_ids_found > 0
        )


def configure_console_encoding() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def _metadata_for(document: PlaceDocument) -> dict[str, str | int | float | bool]:
    metadata: dict[str, str | int | float | bool] = {}
    for key, value in document.metadata.items():
        if value is None:
            if key in {"Category", "OpeningHours"}:
                metadata[key] = ""
                continue
            raise ValueError(
                f"Required metadata field {key} is missing for Id "
                f"{document.document_id}."
            )
        if not isinstance(value, (str, int, float, bool)):
            raise ValueError(
                f"Unsupported metadata type for field {key} "
                f"on Id {document.document_id}."
            )
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError(
                f"Non-finite metadata value for field {key} "
                f"on Id {document.document_id}."
            )
        metadata[key] = value

    missing_fields = REQUIRED_METADATA_FIELDS - metadata.keys()
    if missing_fields:
        raise ValueError(
            f"Missing metadata fields for Id {document.document_id}: "
            f"{', '.join(sorted(missing_fields))}."
        )
    return metadata


def _validate_vectors(
    vectors: list[list[float]],
    expected_count: int,
) -> int:
    if len(vectors) != expected_count:
        raise ValueError(
            f"Expected {expected_count} vectors, received {len(vectors)}."
        )
    if not vectors:
        raise ValueError("No vectors were generated.")

    dimensions = {len(vector) for vector in vectors}
    if len(dimensions) != 1 or 0 in dimensions:
        raise ValueError(f"Vectors have invalid dimensions: {sorted(dimensions)}.")

    non_finite = sum(
        any(not math.isfinite(value) for value in vector)
        for vector in vectors
    )
    if non_finite:
        raise ValueError(f"{non_finite} vectors contain NaN or infinity.")
    return next(iter(dimensions))


def _verify_collection(
    collection: Collection,
    expected_ids: set[str],
    expected_dimension: int,
) -> CollectionVerification:
    total_records = collection.count()
    all_ids: list[str] = []
    dimensions: set[int] = set()
    missing_documents = 0
    incomplete_metadata = 0
    missing_vectors = 0
    non_finite_vectors = 0
    source_ids_found: set[str] = set()

    for offset in range(0, total_records, VERIFY_BATCH_SIZE):
        result = collection.get(
            limit=VERIFY_BATCH_SIZE,
            offset=offset,
            include=["documents", "metadatas", "embeddings"],
        )
        page_ids = result["ids"]
        if not page_ids:
            raise RuntimeError(
                "ChromaDB returned an empty page before all records were read."
            )
        all_ids.extend(page_ids)
        source_ids_found.update(expected_ids.intersection(page_ids))

        documents = result["documents"] or []
        metadatas = result["metadatas"] or []
        embeddings = result["embeddings"]

        for index, record_id in enumerate(page_ids):
            document = documents[index] if index < len(documents) else None
            metadata = metadatas[index] if index < len(metadatas) else None
            vector = embeddings[index] if embeddings is not None else None

            if not isinstance(document, str) or not document.strip():
                missing_documents += 1
            if (
                not isinstance(metadata, dict)
                or not REQUIRED_METADATA_FIELDS.issubset(metadata)
                or any(value is None for value in metadata.values())
            ):
                incomplete_metadata += 1
            if vector is None:
                missing_vectors += 1
                continue

            dimensions.add(len(vector))
            if len(vector) == 0 or any(
                not math.isfinite(float(value)) for value in vector
            ):
                non_finite_vectors += 1

    return CollectionVerification(
        total_records=total_records,
        unique_ids=len(set(all_ids)),
        dimensions=dimensions,
        expected_dimension=expected_dimension,
        missing_documents=missing_documents,
        incomplete_metadata=incomplete_metadata,
        missing_vectors=missing_vectors,
        non_finite_vectors=non_finite_vectors,
        source_ids_found=len(source_ids_found),
    )


def main() -> int:
    configure_console_encoding()

    try:
        decisions = load_duplicate_decisions()
        preparation = prepare_place_documents(iter_places(), decisions)
    except (FileNotFoundError, DuplicateDecisionValidationError) as error:
        print(f"Không thể đọc quyết định trùng lặp: {error}")
        return 1
    except pyodbc.Error as error:
        print(
            "Không thể đọc dữ liệu SQL Server "
            f"({type(error).__name__}); thông tin kết nối được ẩn."
        )
        return 1
    except RuntimeError as error:
        print(f"Không thể chuẩn bị tài liệu: {error}")
        return 1

    documents = preparation.documents
    if not documents:
        print("Không có tài liệu hợp lệ để lập chỉ mục.")
        return 1

    try:
        ids = [document.document_id for document in documents]
        if len(ids) != len(set(ids)):
            raise ValueError("Source SQL Id values are not unique.")
        if any(
            document.document_id != str(document.metadata["Id"])
            for document in documents
        ):
            raise ValueError("A document ID does not match its SQL Server Id.")

        metadata = [_metadata_for(document) for document in documents]
    except (KeyError, ValueError) as error:
        print(f"Dữ liệu đầu vào không hợp lệ: {error}")
        return 1

    embedding_service = EmbeddingService()
    try:
        load_start = time.perf_counter()
        embedding_service.load_model()
        model_load_seconds = time.perf_counter() - load_start

        embedding_start = time.perf_counter()
        vectors = embedding_service.encode(
            [document.content for document in documents],
            batch_size=EMBEDDING_BATCH_SIZE,
        )
        embedding_seconds = time.perf_counter() - embedding_start
        vector_dimension = _validate_vectors(vectors, len(documents))
    except (OSError, RuntimeError, ValueError) as error:
        print(f"Không thể tạo embedding ({type(error).__name__}): {error}")
        return 1

    print("=== Chuẩn bị lập chỉ mục địa điểm ===")
    print(f"Tổng bản ghi SQL Server: {preparation.total_input_records}")
    print(f"Tài liệu Hà Nội hợp lệ: {len(documents)}")
    print(f"Bản ghi ngoài Hà Nội bị loại: {preparation.excluded_non_hanoi}")
    print(
        "Bị loại do thiếu trường bắt buộc: "
        f"{preparation.excluded_missing_required_fields}"
    )
    print(f"Quyết định cặp địa điểm: {preparation.decision_status_counts or 'không có'}")
    print("Không gộp các cặp undetermined.")
    print(f"Embedding đã tạo: {len(vectors)}; chiều vector: {vector_dimension}")
    print(f"Thời gian tải model: {model_load_seconds:.2f} giây")
    print(f"Thời gian tạo embedding: {embedding_seconds:.2f} giây")

    try:
        if settings.chroma_collection_name != "foodai_places":
            raise ValueError(
                "CHROMA_COLLECTION_NAME must be set to 'foodai_places'."
            )
        collection = get_places_collection()
        count_before = collection.count()
        upserted = upsert_place_embeddings(
            collection,
            ids,
            [document.content for document in documents],
            vectors,
            metadata,
            batch_size=UPSERT_BATCH_SIZE,
        )
        verification = _verify_collection(
            collection,
            set(ids),
            expected_dimension=vector_dimension,
        )
    except (ChromaError, OSError, RuntimeError, ValueError) as error:
        print(f"Không thể ghi/kiểm tra ChromaDB ({type(error).__name__}): {error}")
        return 1

    print("=== Kết quả ChromaDB ===")
    print(f"Collection: {settings.chroma_collection_name}")
    print(f"Bản ghi có trước khi upsert: {count_before}")
    print(f"Tài liệu upsert: {upserted}")
    print(f"Tổng bản ghi sau upsert: {verification.total_records}")
    print(
        f"ID duy nhất: {verification.unique_ids}/"
        f"{verification.total_records}"
    )
    print(f"ID từ nguồn hiện tại tìm thấy: {verification.source_ids_found}/{len(ids)}")
    print(f"Chiều vector: {sorted(verification.dimensions)}")
    print(f"Tài liệu thiếu: {verification.missing_documents}")
    print(f"Metadata thiếu/không đầy đủ: {verification.incomplete_metadata}")
    print(f"Vector thiếu: {verification.missing_vectors}")
    print(f"Vector có NaN/Inf hoặc rỗng: {verification.non_finite_vectors}")
    if verification.total_records > upserted:
        print(
            "Các bản ghi cũ/khác được giữ nguyên; không xóa dữ liệu "
            "ngoài các ID được upsert."
        )
    else:
        print("Không xóa hoặc gộp bản ghi nào.")

    if not verification.passed or verification.source_ids_found != len(ids):
        print("KẾT QUẢ: KIỂM TRA THẤT BẠI.")
        return 1

    print("KẾT QUẢ: LẬP CHỈ MỤC VÀ KIỂM TRA THÀNH CÔNG.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
