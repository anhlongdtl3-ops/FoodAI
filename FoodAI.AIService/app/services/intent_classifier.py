import re
import unicodedata
from enum import Enum


class Intent(str, Enum):
    GREETING = "GREETING"
    FOOD_SEARCH = "FOOD_SEARCH"
    FOOD_CRAVING = "FOOD_CRAVING"
    FOOD_INFORMATION = "FOOD_INFORMATION"
    GENERAL_CHAT = "GENERAL_CHAT"
    OUT_OF_SCOPE = "OUT_OF_SCOPE"


def _normalize(text: str) -> str:
    decomposed = unicodedata.normalize("NFD", text.casefold())
    without_marks = "".join(
        character
        for character in decomposed
        if unicodedata.category(character) != "Mn"
    ).replace("đ", "d")
    return " ".join(re.sub(r"[^\w\s]", " ", without_marks).split())


_GREETINGS = {
    "hello",
    "hi",
    "helo",
    "xin chao",
    "xin chao ban",
    "xin chao ban nhe",
    "chao",
    "chao ban",
    "chao ban nhe",
    "chao foodai",
    "hi ban",
    "hello ban",
    "hey",
    "hey ban",
    "good morning",
    "good afternoon",
}
_GENERAL_CHAT_PHRASES = (
    "ban la ai",
    "foodai la gi",
    "food ai la gi",
    "foodai co the giup gi",
    "food ai co the giup gi",
    "ban co the giup gi",
    "ban giup duoc gi",
    "ban co the giup duoc gi",
    "ban lam duoc gi",
    "foodai lam gi",
    "food ai lam gi",
    "toi co the hoi gi",
)
_SEARCH_ACTIONS = (
    "tim",
    "goi y",
    "de xuat",
    "gioi thieu",
    "cho toi xem",
)
_FOOD_TERMS = (
    "nha hang",
    "nha hang nao",
    "quan nao",
    "quan",
    "dia diem nao",
    "quan an",
    "quan cafe",
    "ca phe",
    "coffee",
    "dia diem an uong",
    "dia diem",
    "quan nay",
    "quan do",
    "mon an",
    "an uong",
    "pho",
    "bun",
    "com",
)
_RANKING_TERMS = (
    "ngon nhat",
    "tot nhat",
    "noi tieng nhat",
    "duoc yeu thich nhat",
    "nhieu nguoi danh gia tot",
    "dang thu nhat",
    "chat luong nhat",
    "duoc danh gia cao nhat",
    "danh gia cao nhat",
)
_INFORMATION_TERMS = (
    "mon",
    "thuc don",
    "menu",
    "gia",
    "bao nhieu",
    "gio mo cua",
    "mo cua",
    "dong cua",
    "may gio",
    "danh gia",
    "review",
    "rating",
    "may sao",
    "co phuc vu",
    "co mon",
    "thong tin",
    "the nao",
    "ra sao",
    "bao gio",
    "dang mo",
    "dang dong",
    "ngay bay gio",
    "hien tai",
)
_FOOD_ITEMS = (
    ("trà sữa", "tra sua"),
    ("bún chả", "bun cha"),
    ("pizza", "pizza"),
    ("phở", "pho"),
    ("bún", "bun"),
    ("lẩu", "lau"),
    ("kem", "kem"),
)
_CRAVING_ACTION = re.compile(r"\b(?:muon|them|thich)\s+(?:an|uong)\b")
_CRAVING_ITEM_PATTERN = re.compile(
    r"\b(?:muốn|thèm|thích)\s+(?:ăn|uống)\s+"
    r"(?P<item>.+?)(?=\s+(?:ở|tại|gần|quanh)\b|[,;.!?]|$)",
    re.IGNORECASE,
)
_FOOD_ITEM_PREFIX = re.compile(
    r"^(?:(?:một|món|phần|tô|ly|bát|đĩa)\s+)+",
    re.IGNORECASE,
)
_UNSPECIFIED_FOOD_ITEMS = {
    "gi",
    "gi day",
    "gi do",
    "mon gi",
    "mon gi day",
    "mon gi do",
    "bat ky mon nao",
    "something",
}


def _contains_phrase(text: str, phrase: str) -> bool:
    return re.search(rf"\b{re.escape(phrase)}\b", text) is not None


def extract_food_item(question: str) -> str | None:
    normalized = _normalize(question)
    if "ca phe" in normalized and (
        _CRAVING_ACTION.search(normalized)
        or not re.search(r"\bquan\s+(?:ca phe|cafe)\b", normalized)
    ):
        return "cà phê"
    known_item = next(
        (
            display_name
            for display_name, normalized_name in _FOOD_ITEMS
            if _contains_phrase(normalized, normalized_name)
        ),
        None,
    )
    if known_item:
        return known_item

    craving_match = _CRAVING_ITEM_PATTERN.search(question)
    if craving_match is None:
        return None

    food_item = _FOOD_ITEM_PREFIX.sub("", craving_match.group("item")).strip()
    normalized_food_item = _normalize(food_item)
    if (
        not normalized_food_item
        or normalized_food_item in _UNSPECIFIED_FOOD_ITEMS
        or normalized_food_item.startswith("gi ")
    ):
        return None
    return food_item


def is_nearby_query(question: str) -> bool:
    normalized = _normalize(question)
    return re.search(
        r"\b(?:o\s+)?(?:gan|quanh)\s+"
        r"(?:day|cho toi|toi|minh|vi tri hien tai)\b",
        normalized,
    ) is not None


def classify_intent(question: str) -> Intent:
    normalized = _normalize(question)
    if normalized in _GREETINGS:
        return Intent.GREETING

    if any(
        _contains_phrase(normalized, phrase)
        for phrase in _GENERAL_CHAT_PHRASES
    ):
        return Intent.GENERAL_CHAT

    has_food_context = any(
        _contains_phrase(normalized, term) for term in _FOOD_TERMS
    ) or extract_food_item(question) is not None
    has_information_request = any(
        _contains_phrase(normalized, term) for term in _INFORMATION_TERMS
    )
    if has_food_context and has_information_request:
        return Intent.FOOD_INFORMATION

    if _CRAVING_ACTION.search(normalized):
        return Intent.FOOD_CRAVING

    if has_food_context and any(
        _contains_phrase(normalized, term) for term in _RANKING_TERMS
    ):
        return Intent.FOOD_SEARCH

    if any(
        _contains_phrase(normalized, action) for action in _SEARCH_ACTIONS
    ) and (
        has_food_context
        or re.search(r"\b(?:o|tai|quanh|gan)\b", normalized)
    ):
        return Intent.FOOD_SEARCH

    if has_food_context and re.search(
        r"\b(?:o|tai|quanh|gan)\b", normalized
    ):
        return Intent.FOOD_SEARCH

    return Intent.OUT_OF_SCOPE
