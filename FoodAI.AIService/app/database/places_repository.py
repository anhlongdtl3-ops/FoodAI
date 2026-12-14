from collections.abc import Iterator
from dataclasses import dataclass

from app.database.sql_server import connect_sql_server

PLACES_QUERY = """
SELECT Id, PlaceId, Name, Address, Category, Latitude, Longitude, OpeningHours
FROM dbo.GeoapifyPlaces
ORDER BY Id
"""
ADDRESS_FRAGMENT_QUERY = """
SELECT Id, Address
FROM dbo.GeoapifyPlaces
WHERE Address IS NOT NULL AND CHARINDEX(LOWER(?), LOWER(Address)) > 0
ORDER BY Id
"""
AREA_COMPONENT_PREFIXES = (
    "phường ",
    "quận ",
    "huyện ",
    "xã ",
    "thị xã ",
    "thị trấn ",
)


@dataclass(frozen=True)
class GeoapifyPlaceRecord:
    id: int
    place_id: str | None
    name: str | None
    address: str | None
    category: str | None
    latitude: float | None
    longitude: float | None
    opening_hours: str | None


@dataclass(frozen=True)
class PlaceAddressLookup:
    addresses_by_id: dict[int, str]
    mention_count: int


def address_confirms_area(address: str, area: str) -> bool:
    normalized_area = " ".join(area.split()).casefold()
    for component in address.split(","):
        normalized_component = " ".join(component.split()).casefold()
        if normalized_component == normalized_area:
            return True
        if any(
            normalized_component.startswith(prefix)
            and normalized_component[len(prefix) :] == normalized_area
            for prefix in AREA_COMPONENT_PREFIXES
        ):
            return True
    return False


def iter_places(batch_size: int = 500) -> Iterator[GeoapifyPlaceRecord]:
    if batch_size < 1:
        raise ValueError("batch_size must be greater than zero")

    connection = connect_sql_server()
    cursor = None

    try:
        cursor = connection.cursor()
        cursor.arraysize = batch_size
        cursor.execute(PLACES_QUERY)

        while rows := cursor.fetchmany(batch_size):
            for row in rows:
                yield GeoapifyPlaceRecord(
                    id=row.Id,
                    place_id=row.PlaceId,
                    name=row.Name,
                    address=row.Address,
                    category=row.Category,
                    latitude=row.Latitude,
                    longitude=row.Longitude,
                    opening_hours=row.OpeningHours,
                )
    finally:
        try:
            if cursor is not None:
                cursor.close()
        finally:
            connection.close()


def find_places_by_address_fragment(fragment: str) -> PlaceAddressLookup:
    normalized_fragment = fragment.strip()
    if not normalized_fragment:
        raise ValueError("Address fragment must not be blank.")

    connection = connect_sql_server()
    cursor = None

    try:
        cursor = connection.cursor()
        cursor.execute(ADDRESS_FRAGMENT_QUERY, normalized_fragment)
        rows = cursor.fetchall()
        mentions = [
            row
            for row in rows
            if isinstance(row.Address, str)
            and normalized_fragment.casefold() in row.Address.casefold()
        ]
        return PlaceAddressLookup(
            addresses_by_id={
                row.Id: row.Address
                for row in mentions
                if address_confirms_area(row.Address, normalized_fragment)
            },
            mention_count=len(mentions),
        )
    finally:
        try:
            if cursor is not None:
                cursor.close()
        finally:
            connection.close()
