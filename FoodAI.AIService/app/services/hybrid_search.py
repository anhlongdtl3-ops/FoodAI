import re
from dataclasses import dataclass, replace
from time import perf_counter

import pyodbc

from app.database.places_repository import find_places_by_address_fragment
from app.services.intent_classifier import extract_food_item
from app.services.semantic_search import (
    SemanticPlaceMatch,
    SemanticSearchResult,
    SemanticSearchService,
    SemanticSearchUnavailableError,
    semantic_search_service,
)

_LOCATION_MARKER = re.compile(r"\b(?:ở|tại|quanh|gần)\s+(.+)$", re.IGNORECASE)
_RELATIVE_LOCATION_MARKER = re.compile(
    r"\b(?:ở\s+)?(?:gần|quanh)\s+"
    r"(?:đây|chỗ\s+tôi|tôi|mình|vị\s+trí\s+hiện\s+tại)\b"
    r"(?:\s+được\s+(?:không|k))?",
    re.IGNORECASE,
)
_ADMIN_AREA_MARKER = re.compile(
    r"\b(?:quận|huyện|phường|xã|thị xã|thị trấn)\s+(.+)$",
    re.IGNORECASE,
)
_AREA_PREFIX = re.compile(
    r"^(?:(?:khu vực|quận|huyện|phường|xã|thị xã|thị trấn)\s+)+",
    re.IGNORECASE,
)
_AREA_TRAILING_TEXT = re.compile(
    r"[,;.!?]|\s+(?:bán|phục vụ|món|giá|đánh giá|thực đơn|menu|"
    r"ngon|rẻ|tốt|và|nhưng|nhé|giúp tôi|cho tôi)\b.*$|"
    r"(?<!không)\s+có\b.*$",
    re.IGNORECASE,
)
_TOKEN_PATTERN = re.compile(r"[^\W_]+", re.UNICODE)
_STOP_WORDS = {
    "cho",
    "giúp",
    "hãy",
    "mình",
    "muốn",
    "nào",
    "nhé",
    "tìm",
    "tôi",
    "với",
}
_PLACE_TYPE_PHRASES = (
    ("cafe", ("quán cà phê", "cà phê", "cafe", "coffee")),
    ("restaurant", ("nhà hàng", "restaurant")),
    ("food_place", ("địa điểm ăn uống", "quán ăn", "ăn uống")),
)
_PLACE_TYPE_CATEGORY_PREFIXES = {
    "restaurant": ("catering.restaurant",),
    "cafe": ("catering.cafe",),
    "food_place": (
        "catering.bar",
        "catering.biergarten",
        "catering.cafe",
        "catering.fast_food",
        "catering.food_court",
        "catering.ice_cream",
        "catering.pub",
        "catering.restaurant",
    ),
}
_FOOD_ITEM_CATEGORY_PREFIXES = {
    "kem": ("catering.ice_cream",),
    "trà sữa": ("catering.cafe.bubble_tea",),
    "cà phê": ("catering.cafe.coffee",),
    "pizza": (
        "catering.fast_food.pizza",
        "catering.restaurant.pizza",
    ),
}
_CATEGORY_CONFLICTS = {
    "restaurant": ("catering.cafe",),
    "cafe": ("catering.restaurant",),
}
_TYPED_SEARCH_CANDIDATE_MULTIPLIER = 5
_MAX_SEARCH_CANDIDATES = 50
_DEFAULT_REQUESTED_COUNT = 5
_MAX_REQUESTED_COUNT = 50
_COUNTABLE_PLACE = (
    r"(?:quán(?:\s+(?:cafe|cà\s+phê|ăn|ăn\s+uống))?|"
    r"nhà\s+hàng|địa\s+điểm(?:\s+ăn\s+uống)?)"
)
_REQUESTED_COUNT_PATTERN = re.compile(
    rf"(?<!\w)(?P<count>-?\d+|một|hai|ba|bốn|tư|năm|sáu|bảy|tám|chín|mười)"
    rf"\s+{_COUNTABLE_PLACE}\b",
    re.IGNORECASE,
)
_ALL_PLACES_PATTERN = re.compile(
    rf"\b(?:tất\s+cả|mọi)\s+(?:các\s+)?{_COUNTABLE_PLACE}\b",
    re.IGNORECASE,
)
_COUNT_WORDS = {
    "một": 1,
    "hai": 2,
    "ba": 3,
    "bốn": 4,
    "tư": 4,
    "năm": 5,
    "sáu": 6,
    "bảy": 7,
    "tám": 8,
    "chín": 9,
    "mười": 10,
}
_RANKING_CRITERIA = (
    ("taste", ("ngon nhất",)),
    ("quality", ("tốt nhất", "chất lượng nhất")),
    ("popularity", ("nổi tiếng nhất", "được yêu thích nhất")),
    (
        "rating",
        (
            "nhiều người đánh giá tốt",
            "được đánh giá cao nhất",
            "đánh giá cao nhất",
        ),
    ),
    ("worth_trying", ("đáng thử nhất",)),
)


class HybridSearchUnavailableError(RuntimeError):
    pass


@dataclass(frozen=True)
class ParsedHybridQuery:
    semantic_query: str
    keywords: list[str]
    place_type: str | None
    food_item: str | None
    category_filter: str | None
    area: str | None
    requested_count: int
    ranking_criterion: str | None


@dataclass(frozen=True)
class HybridSearchResult:
    results: list[SemanticPlaceMatch]
    semantic_candidates: int
    sql_address_matches: int | None
    address_mentions: int | None
    area_evidence_status: str | None
    detected_area: str | None
    place_type: str | None
    keywords: list[str]
    search_time_ms: float


def _category_has_prefix(category_tokens: set[str], prefix: str) -> bool:
    return any(
        token == prefix or token.startswith(f"{prefix}.")
        for token in category_tokens
    )


def _category_matches_place_type(
    category: str | None,
    place_type: str,
) -> bool:
    prefixes = _PLACE_TYPE_CATEGORY_PREFIXES.get(place_type)
    if not category or prefixes is None:
        return False

    category_tokens = {
        token.strip().casefold()
        for token in category.split(",")
        if token.strip()
    }
    if not any(
        _category_has_prefix(category_tokens, prefix)
        for prefix in prefixes
    ):
        return False

    return not any(
        _category_has_prefix(category_tokens, conflict)
        for conflict in _CATEGORY_CONFLICTS.get(place_type, ())
    )


def _category_matches_food_item(
    category: str | None,
    food_item: str | None,
) -> bool:
    prefixes = _FOOD_ITEM_CATEGORY_PREFIXES.get(food_item or "")
    if not category or prefixes is None:
        return prefixes is None

    category_tokens = {
        token.strip().casefold()
        for token in category.split(",")
        if token.strip()
    }
    return any(
        _category_has_prefix(category_tokens, prefix)
        for prefix in prefixes
    )


def _candidate_limit(
    top_k: int,
    place_type: str | None,
    category_filter: str | None,
) -> int:
    if place_type is None and category_filter is None:
        return top_k
    return min(
        _MAX_SEARCH_CANDIDATES,
        top_k * _TYPED_SEARCH_CANDIDATE_MULTIPLIER,
    )


def _requested_count(query: str) -> int:
    if _ALL_PLACES_PATTERN.search(query):
        return _MAX_REQUESTED_COUNT

    match = _REQUESTED_COUNT_PATTERN.search(query)
    if match is None:
        return _DEFAULT_REQUESTED_COUNT

    raw_count = match.group("count").casefold()
    count = _COUNT_WORDS.get(raw_count)
    if count is None:
        count = int(raw_count)
    return max(1, min(count, _MAX_REQUESTED_COUNT))


def _ranking_criterion(query: str) -> str | None:
    for criterion, phrases in _RANKING_CRITERIA:
        if any(
            re.search(rf"\b{re.escape(phrase)}\b", query, re.IGNORECASE)
            for phrase in phrases
        ):
            return criterion
    return None


def parse_hybrid_query(query: str) -> ParsedHybridQuery:
    normalized_query = " ".join(query.split())
    area_query = _RELATIVE_LOCATION_MARKER.sub("", normalized_query)
    area_query = " ".join(area_query.strip(" \t\r\n.,!?;:").split())
    area_match = _LOCATION_MARKER.search(area_query)
    if area_match is None:
        area_match = _ADMIN_AREA_MARKER.search(area_query)

    area: str | None = None
    semantic_query = area_query
    if area_match is not None:
        raw_area = _AREA_TRAILING_TEXT.split(area_match.group(1), maxsplit=1)[0]
        raw_area = raw_area.strip(" \t\r\n.,!?;:")
        normalized_area = _AREA_PREFIX.sub("", raw_area).strip(" \t\r\n.,!?;:")
        if normalized_area:
            area = normalized_area
            semantic_query = area_query[: area_match.start()].strip(
                " \t\r\n,;:-"
            )
            if not semantic_query:
                semantic_query = area_query

    lowered_query = normalized_query.casefold()
    place_type = next(
        (
            place_type
            for place_type, phrases in _PLACE_TYPE_PHRASES
            if any(phrase in lowered_query for phrase in phrases)
        ),
        None,
    )
    food_item = extract_food_item(normalized_query)
    category_filter = (
        ",".join(_FOOD_ITEM_CATEGORY_PREFIXES[food_item])
        if food_item in _FOOD_ITEM_CATEGORY_PREFIXES
        else None
    )
    keywords = [
        token
        for token in _TOKEN_PATTERN.findall(semantic_query.casefold())
        if token not in _STOP_WORDS
    ]

    return ParsedHybridQuery(
        semantic_query=semantic_query,
        keywords=keywords,
        place_type=place_type,
        food_item=food_item,
        category_filter=category_filter,
        area=area,
        requested_count=_requested_count(normalized_query),
        ranking_criterion=_ranking_criterion(normalized_query),
    )


class HybridSearchService:
    def __init__(
        self,
        semantic_service: SemanticSearchService | None = None,
    ) -> None:
        self._semantic_service = semantic_service or semantic_search_service

    def search(
        self,
        query: str,
        top_k: int | None = None,
    ) -> HybridSearchResult:
        normalized_query = query.strip()
        if not normalized_query:
            raise ValueError("Search query must not be blank.")

        parsed = parse_hybrid_query(normalized_query)
        result_limit = (
            parsed.requested_count if top_k is None else top_k
        )
        if result_limit < 1 or result_limit > _MAX_REQUESTED_COUNT:
            raise ValueError("top_k must be between 1 and 50.")

        started_at = perf_counter()
        candidate_limit = _candidate_limit(
            result_limit,
            parsed.place_type,
            parsed.category_filter,
        )

        if parsed.area is None:
            semantic_result = self._semantic_service.search(
                normalized_query,
                top_k=candidate_limit,
            )
            results = semantic_result.results
            if parsed.place_type is not None:
                results = [
                    match
                    for match in results
                    if _category_matches_place_type(
                        match.category,
                        parsed.place_type,
                    )
                ][:result_limit]
            if parsed.category_filter is not None:
                results = [
                    match
                    for match in results
                    if _category_matches_food_item(
                        match.category,
                        parsed.food_item,
                    )
                ][:result_limit]
            return HybridSearchResult(
                results=results,
                semantic_candidates=len(semantic_result.results),
                sql_address_matches=None,
                address_mentions=None,
                area_evidence_status=None,
                detected_area=None,
                place_type=parsed.place_type,
                keywords=parsed.keywords,
                search_time_ms=(perf_counter() - started_at) * 1000,
            )

        try:
            address_lookup = find_places_by_address_fragment(parsed.area)
            address_matches = address_lookup.addresses_by_id
            semantic_result: SemanticSearchResult
            if address_matches:
                semantic_result = self._semantic_service.search_for_place_ids(
                    parsed.semantic_query,
                    list(address_matches),
                    top_k=candidate_limit,
                )
            else:
                semantic_result = SemanticSearchResult(
                    results=[],
                    search_time_ms=0,
                )
        except SemanticSearchUnavailableError as error:
            raise HybridSearchUnavailableError(
                "Hybrid search could not access ChromaDB."
            ) from error
        except (pyodbc.Error, RuntimeError, OSError) as error:
            raise HybridSearchUnavailableError(
                "Hybrid search could not read SQL Server or ChromaDB."
            ) from error

        results = [
            replace(match, address=address_matches[match.id])
            for match in semantic_result.results
            if match.id in address_matches
        ]
        if parsed.place_type is not None:
            results = [
                match
                for match in results
                if _category_matches_place_type(
                    match.category,
                    parsed.place_type,
                )
            ]
        if parsed.category_filter is not None:
            results = [
                match
                for match in results
                if _category_matches_food_item(
                    match.category,
                    parsed.food_item,
                )
            ]

        return HybridSearchResult(
            results=results[:result_limit],
            semantic_candidates=len(semantic_result.results),
            sql_address_matches=len(address_matches),
            address_mentions=address_lookup.mention_count,
            area_evidence_status=(
                "confirmed" if address_matches else "insufficient"
            ),
            detected_area=parsed.area,
            place_type=parsed.place_type,
            keywords=parsed.keywords,
            search_time_ms=(perf_counter() - started_at) * 1000,
        )


hybrid_search_service = HybridSearchService()


def has_confirmed_area(area: str) -> bool:
    normalized_area = area.strip()
    if not normalized_area:
        return False

    try:
        lookup = find_places_by_address_fragment(normalized_area)
    except (pyodbc.Error, RuntimeError, OSError) as error:
        raise HybridSearchUnavailableError(
            "Area validation could not read SQL Server."
        ) from error

    return bool(lookup.addresses_by_id)
