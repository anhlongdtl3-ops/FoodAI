from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from difflib import SequenceMatcher
from itertools import combinations

from app.database.places_repository import GeoapifyPlaceRecord
from app.services.places_inspection import is_hanoi_address

ADDRESS_SIMILARITY_THRESHOLD = 0.85
NEARBY_DISTANCE_METERS = 100.0
EARTH_RADIUS_METERS = 6_371_000.0


@dataclass(frozen=True)
class DuplicateCandidate:
    match_type: str
    first: GeoapifyPlaceRecord
    second: GeoapifyPlaceRecord
    distance_meters: float | None
    address_similarity: float


@dataclass(frozen=True)
class DuplicateInspectionReport:
    hanoi_records: int
    eligible_records: int
    excluded_invalid_records: int
    exact_name_address_pairs: int
    exact_pairs_with_category_difference: int
    similar_address_nearby_pairs: int
    candidates: list[DuplicateCandidate]


def normalize_for_comparison(value: str) -> str:
    return " ".join(value.split()).casefold()


def _is_valid_coordinate(latitude: float | None, longitude: float | None) -> bool:
    return (
        latitude is not None
        and longitude is not None
        and -90 <= latitude <= 90
        and -180 <= longitude <= 180
    )


def _distance_meters(
    first: GeoapifyPlaceRecord,
    second: GeoapifyPlaceRecord,
) -> float | None:
    if not _is_valid_coordinate(first.latitude, first.longitude):
        return None
    if not _is_valid_coordinate(second.latitude, second.longitude):
        return None

    from math import atan2, cos, radians, sin, sqrt

    first_latitude = radians(first.latitude)
    second_latitude = radians(second.latitude)
    latitude_delta = second_latitude - first_latitude
    longitude_delta = radians(second.longitude - first.longitude)

    haversine = (
        sin(latitude_delta / 2) ** 2
        + cos(first_latitude)
        * cos(second_latitude)
        * sin(longitude_delta / 2) ** 2
    )
    haversine = min(1.0, max(0.0, haversine))
    central_angle = 2 * atan2(sqrt(haversine), sqrt(1 - haversine))
    return EARTH_RADIUS_METERS * central_angle


def _category_differs(
    first: GeoapifyPlaceRecord,
    second: GeoapifyPlaceRecord,
) -> bool:
    first_category = normalize_for_comparison(first.category or "")
    second_category = normalize_for_comparison(second.category or "")
    return first_category != second_category


def _candidate(
    first: GeoapifyPlaceRecord,
    second: GeoapifyPlaceRecord,
    match_type: str,
    address_similarity: float,
) -> DuplicateCandidate:
    return DuplicateCandidate(
        match_type=match_type,
        first=first,
        second=second,
        distance_meters=_distance_meters(first, second),
        address_similarity=address_similarity,
    )


def inspect_duplicates(
    places: Iterable[GeoapifyPlaceRecord],
) -> DuplicateInspectionReport:
    hanoi_records = 0
    eligible: list[GeoapifyPlaceRecord] = []
    excluded_invalid_records = 0

    for place in places:
        if not is_hanoi_address(place.address or ""):
            continue

        hanoi_records += 1
        if (
            place.name is None
            or not place.name.strip()
            or place.address is None
            or not place.address.strip()
            or place.place_id is None
            or not place.place_id.strip()
        ):
            excluded_invalid_records += 1
            continue

        eligible.append(place)

    by_name: dict[str, list[GeoapifyPlaceRecord]] = defaultdict(list)
    for place in eligible:
        by_name[normalize_for_comparison(place.name or "")].append(place)

    candidates: list[DuplicateCandidate] = []
    exact_name_address_pairs = 0
    exact_pairs_with_category_difference = 0
    similar_address_nearby_pairs = 0

    for same_name_places in by_name.values():
        by_address: dict[str, list[GeoapifyPlaceRecord]] = defaultdict(list)
        for place in same_name_places:
            by_address[normalize_for_comparison(place.address or "")].append(place)

        for same_address_places in by_address.values():
            for first, second in combinations(same_address_places, 2):
                category_differs = _category_differs(first, second)
                match_type = (
                    "exact_name_address_category_diff"
                    if category_differs
                    else "exact_name_address"
                )
                candidates.append(
                    _candidate(first, second, match_type, address_similarity=1.0)
                )
                exact_name_address_pairs += 1
                exact_pairs_with_category_difference += category_differs

        for first, second in combinations(same_name_places, 2):
            first_address = normalize_for_comparison(first.address or "")
            second_address = normalize_for_comparison(second.address or "")
            if first_address == second_address:
                continue

            distance = _distance_meters(first, second)
            if distance is None or distance > NEARBY_DISTANCE_METERS:
                continue

            similarity = SequenceMatcher(
                None,
                first_address,
                second_address,
                autojunk=False,
            ).ratio()
            if similarity < ADDRESS_SIMILARITY_THRESHOLD:
                continue

            candidates.append(
                DuplicateCandidate(
                    match_type="similar_address_nearby",
                    first=first,
                    second=second,
                    distance_meters=distance,
                    address_similarity=similarity,
                )
            )
            similar_address_nearby_pairs += 1

    return DuplicateInspectionReport(
        hanoi_records=hanoi_records,
        eligible_records=len(eligible),
        excluded_invalid_records=excluded_invalid_records,
        exact_name_address_pairs=exact_name_address_pairs,
        exact_pairs_with_category_difference=exact_pairs_with_category_difference,
        similar_address_nearby_pairs=similar_address_nearby_pairs,
        candidates=candidates,
    )
