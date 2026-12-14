from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from app.database.places_repository import GeoapifyPlaceRecord
from app.services.duplicate_decisions import DuplicateDecision
from app.services.places_inspection import is_hanoi_address


@dataclass(frozen=True)
class PlaceDocument:
    document_id: str
    content: str
    metadata: dict[str, int | str | float | None]


@dataclass(frozen=True)
class PlaceDocumentPreparationReport:
    total_input_records: int
    hanoi_records: int
    excluded_non_hanoi: int
    unknown_location_records: int
    missing_name_in_hanoi: int
    missing_address_records: int
    missing_place_id_in_hanoi: int
    excluded_missing_required_fields: int
    documents: list[PlaceDocument]
    documents_missing_category: int
    documents_missing_opening_hours: int
    decision_status_counts: dict[str, int]


def _is_missing(value: str | None) -> bool:
    return value is None or not value.strip()


def _clean_text(value: str) -> str:
    return " ".join(value.split())


def _build_document(place: GeoapifyPlaceRecord) -> PlaceDocument:
    name = _clean_text(place.name or "")
    address = _clean_text(place.address or "")
    lines = [
        f"Tên địa điểm: {name}",
        f"Địa chỉ: {address}",
    ]

    if not _is_missing(place.category):
        lines.append(f"Loại địa điểm: {_clean_text(place.category or '')}")
    if not _is_missing(place.opening_hours):
        lines.append(f"Giờ mở cửa: {_clean_text(place.opening_hours or '')}")

    return PlaceDocument(
        document_id=str(place.id),
        content="\n".join(lines),
        metadata={
            "Id": place.id,
            "PlaceId": place.place_id,
            "Name": place.name,
            "Address": place.address,
            "Category": place.category,
            "Latitude": place.latitude,
            "Longitude": place.longitude,
            "OpeningHours": place.opening_hours,
        },
    )


def prepare_place_documents(
    places: Iterable[GeoapifyPlaceRecord],
    decisions: Sequence[DuplicateDecision],
) -> PlaceDocumentPreparationReport:
    total_input_records = 0
    hanoi_records = 0
    unknown_location_records = 0
    missing_name_in_hanoi = 0
    missing_address_records = 0
    missing_place_id_in_hanoi = 0
    documents_missing_category = 0
    documents_missing_opening_hours = 0
    documents: list[PlaceDocument] = []

    for place in places:
        total_input_records += 1
        if _is_missing(place.address):
            unknown_location_records += 1
            missing_address_records += 1
            continue
        if not is_hanoi_address(place.address or ""):
            continue

        hanoi_records += 1
        name_missing = _is_missing(place.name)
        place_id_missing = _is_missing(place.place_id)

        missing_name_in_hanoi += name_missing
        missing_place_id_in_hanoi += place_id_missing

        if name_missing or place_id_missing:
            continue

        documents.append(_build_document(place))
        documents_missing_category += _is_missing(place.category)
        documents_missing_opening_hours += _is_missing(place.opening_hours)

    decision_status_counts = Counter(decision.status for decision in decisions)

    return PlaceDocumentPreparationReport(
        total_input_records=total_input_records,
        hanoi_records=hanoi_records,
        excluded_non_hanoi=(
            total_input_records - hanoi_records - unknown_location_records
        ),
        unknown_location_records=unknown_location_records,
        missing_name_in_hanoi=missing_name_in_hanoi,
        missing_address_records=missing_address_records,
        missing_place_id_in_hanoi=missing_place_id_in_hanoi,
        excluded_missing_required_fields=hanoi_records - len(documents),
        documents=documents,
        documents_missing_category=documents_missing_category,
        documents_missing_opening_hours=documents_missing_opening_hours,
        decision_status_counts=dict(decision_status_counts),
    )
