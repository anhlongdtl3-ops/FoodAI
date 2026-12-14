from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
import unicodedata

from app.database.places_repository import GeoapifyPlaceRecord


@dataclass(frozen=True)
class PlacesInspectionReport:
    total_records: int
    missing_name: int
    missing_address: int
    missing_category: int
    hanoi_records: int
    outside_hanoi_records: int
    unknown_location_records: int
    missing_place_id: int
    valid_name_and_address: int
    duplicate_place_ids: dict[str, int]
    valid_samples: list[GeoapifyPlaceRecord]


def _is_missing(value: str | None) -> bool:
    return value is None or not value.strip()


def is_hanoi_address(value: str) -> bool:
    decomposed = unicodedata.normalize("NFD", value.casefold().replace("đ", "d"))
    normalized = "".join(
        character
        for character in decomposed
        if unicodedata.category(character) != "Mn"
    )
    return "ha noi" in normalized


def inspect_places(
    places: Iterable[GeoapifyPlaceRecord],
    sample_limit: int = 10,
) -> PlacesInspectionReport:
    if sample_limit < 0:
        raise ValueError("sample_limit cannot be negative")

    total_records = 0
    missing_name = 0
    missing_address = 0
    missing_category = 0
    hanoi_records = 0
    outside_hanoi_records = 0
    unknown_location_records = 0
    missing_place_id = 0
    valid_name_and_address = 0
    place_id_counts: Counter[str] = Counter()
    valid_samples: list[GeoapifyPlaceRecord] = []

    for place in places:
        total_records += 1
        name_missing = _is_missing(place.name)
        address_missing = _is_missing(place.address)

        missing_name += name_missing
        missing_address += address_missing
        missing_category += _is_missing(place.category)

        if _is_missing(place.place_id):
            missing_place_id += 1
        else:
            normalized_place_id = (place.place_id or "").strip().casefold()
            place_id_counts[normalized_place_id] += 1

        if address_missing:
            unknown_location_records += 1
        elif is_hanoi_address(place.address or ""):
            hanoi_records += 1
        else:
            outside_hanoi_records += 1

        if not name_missing and not address_missing:
            valid_name_and_address += 1
            if len(valid_samples) < sample_limit:
                valid_samples.append(place)

    duplicates = {
        place_id: count
        for place_id, count in place_id_counts.items()
        if count > 1
    }

    return PlacesInspectionReport(
        total_records=total_records,
        missing_name=missing_name,
        missing_address=missing_address,
        missing_category=missing_category,
        hanoi_records=hanoi_records,
        outside_hanoi_records=outside_hanoi_records,
        unknown_location_records=unknown_location_records,
        missing_place_id=missing_place_id,
        valid_name_and_address=valid_name_and_address,
        duplicate_place_ids=duplicates,
        valid_samples=valid_samples,
    )
