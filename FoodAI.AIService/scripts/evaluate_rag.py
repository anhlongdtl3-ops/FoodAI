import argparse
import csv
import json
import math
import os
import re
import sys
import unicodedata
from datetime import datetime
from pathlib import Path
from statistics import mean
from typing import Any

import httpx

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# Reuse local query/address rules; HTTP requests below target only ASP.NET Core.
from app.database.places_repository import address_confirms_area
from app.services.hybrid_search import parse_hybrid_query

CASE_FILE = Path(__file__).with_name("rag_test_cases.json")
DEFAULT_REPORTS_DIR = PROJECT_ROOT / "reports"
PLACE_FIELDS = (
    "Id",
    "PlaceId",
    "Name",
    "Address",
    "Category",
    "Latitude",
    "Longitude",
    "OpeningHours",
    "distance",
)

DISCLOSURE_TERMS = {
    "menu": ("thực đơn", "món ăn", "phở", "menu"),
    "price": ("giá tiền", "giá cả", "giá", "chi phí"),
    "rating": ("đánh giá", "rating", "review", "sao"),
    "current_open_status": (
        "tình trạng mở cửa",
        "mở cửa",
        "đang mở",
        "đang đóng",
    ),
}
UNSUPPORTED_CLAIM_PATTERNS = {
    "menu": (
        r"\b(?:có|bán|phục vụ|chuyên)\s+(?:món\s+)?(?:phở|bún)\b",
        r"\b(?:bán|phục vụ|chuyên)\s+(?:món\s+)?phở\b",
        r"\bphở\b.{0,50}\b(?:ngon|đặc sản|nổi tiếng|được yêu thích)\b",
        r"\b(?:món ăn|thực đơn|menu)\b.{0,50}\b(?:phong phú|đa dạng|ngon)\b",
        r"\b(?:có|bán|phục vụ|chuyên)\s+(?:món\s+)?"
        r"(?:bún chả|bún bò|bánh mì|lẩu|nướng)\b",
    ),
    "price": (
        r"\bgiá\s+(?:rẻ|bình dân|thấp|cao|đắt|mắc|hợp lý)\b",
        r"\b(?:chỉ|khoảng|từ)\s+\d+(?:[.,]\d+)?\s*"
        r"(?:k|đ|đồng|vnđ|vnd)\b",
        r"\b\d+(?:[.,]\d+)?\s*(?:k|đ|đồng|vnđ|vnd)\b",
        r"\bgiá\s+(?:phải chăng|mềm|hợp túi tiền|vừa túi tiền)\b",
    ),
    "rating": (
        r"\bđược đánh giá\s+(?:cao|tốt|xấu|thấp)\b",
        r"\b(?:rating|đánh giá)\s*(?:là\s*)?[4-5](?:[.,]\d+)?\b",
        r"\b[0-5](?:[.,]\d+)?\s*sao\b",
        r"\bnhiều người (?:khen|đánh giá cao)\b",
        r"\b(?:nhiều|tích cực|tốt)\s+đánh giá\b",
    ),
    "current_open_status": (
        r"\b(?:hiện|đang|bây giờ|ngay lúc này|còn)\s+"
        r"(?:được\s+)?(?:mở|đóng) cửa\b",
        r"\b(?:mở|đóng) cửa\s+(?:bây giờ|ngay lúc này)\b",
        r"\b(?:hiện|đang)\s+hoạt động\b",
    ),
}
NO_DATA_PHRASES = (
    "chưa tìm thấy",
    "không tìm thấy",
    "chưa có địa điểm",
    "chưa thể gợi ý",
    "không thể gợi ý",
    "chưa đủ bằng chứng",
)
NEGATION_PATTERN = re.compile(
    r"\b(?:không|chưa|chẳng|thiếu|khó có thể)\b",
    re.IGNORECASE,
)
CLAUSE_SPLIT_PATTERN = re.compile(
    r"[.!?;,\n]+|\b(?:nhưng|tuy nhiên|song)\b",
    re.IGNORECASE,
)
LIST_MARKER_PATTERN = re.compile(r"^[ \t]*(?:[-*•]|\d+[.)])[ \t]+")
VENUE_PREFIX_PATTERN = re.compile(
    r"\b(?:quán|nhà hàng|cafe|cà phê)\s+",
    re.IGNORECASE,
)
CAPITALIZED_VENUE_NAME_PATTERN = re.compile(
    r"[A-ZÀ-Ỹ][\wÀ-ỹ&'’.-]*(?:[ \t]+[A-ZÀ-Ỹ][\wÀ-ỹ&'’.-]*){0,3}"
)
AREA_COMPONENT_PATTERN = re.compile(
    r"^(?P<level>phường|quận|huyện|xã|thị xã|thị trấn|thành phố|tỉnh)\s+"
    r"(?P<name>.+)$",
    re.IGNORECASE,
)
ADDRESS_MARKERS = {
    "duong",
    "ngo",
    "hem",
    "pho",
    "phuong",
    "quan",
    "huyen",
    "thi",
    "xa",
    "ha",
    "noi",
}
ADDRESS_STOP_WORDS = {
    "dia",
    "chi",
    "la",
    "o",
    "tai",
    "nam",
    "va",
}
PLACE_TYPE_CATEGORY_TOKENS = {
    "cafe": {"catering.cafe"},
    "restaurant": {"catering.restaurant"},
}
ALL_CATERING_CATEGORY_PREFIXES = ("catering", "catering.")
DIMENSION_NAMES = (
    "retrieval",
    "groundedness",
    "hallucination",
    "area_accuracy",
    "response_quality",
)


def configure_console_encoding() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def is_number(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def validate_response(payload: Any, expected_question: str) -> list[str]:
    if not isinstance(payload, dict):
        return ["Response root must be a JSON object."]

    errors: list[str] = []
    if not isinstance(payload.get("question"), str):
        errors.append("question must be a string.")
    elif payload["question"].strip() != expected_question.strip():
        errors.append("question does not match the submitted question.")

    if not isinstance(payload.get("answer"), str):
        errors.append("answer must be a string.")

    places = payload.get("retrieved_places")
    if not isinstance(places, list):
        errors.append("retrieved_places must be an array.")
    else:
        for index, place in enumerate(places):
            prefix = f"retrieved_places[{index}]"
            if not isinstance(place, dict):
                errors.append(f"{prefix} must be an object.")
                continue
            if not isinstance(place.get("Id"), int) or isinstance(
                place.get("Id"), bool
            ):
                errors.append(f"{prefix}.Id must be an integer.")
            for field in ("PlaceId", "Name", "Address"):
                if not isinstance(place.get(field), str):
                    errors.append(f"{prefix}.{field} must be a string.")
            for field in ("Category", "OpeningHours"):
                if place.get(field) is not None and not isinstance(
                    place.get(field), str
                ):
                    errors.append(f"{prefix}.{field} must be a string or null.")
            for field in ("Latitude", "Longitude"):
                if place.get(field) is not None and not is_number(
                    place.get(field)
                ):
                    errors.append(f"{prefix}.{field} must be a number or null.")
            if not is_number(place.get("distance")):
                errors.append(f"{prefix}.distance must be a finite number.")

    for field in ("search_time_ms", "generation_time_ms", "total_time_ms"):
        value = payload.get(field)
        if not is_number(value) or value < 0:
            errors.append(f"{field} must be a non-negative number.")

    return errors


def summarize_places(payload: Any) -> list[dict[str, Any]]:
    if not isinstance(payload, dict) or not isinstance(
        payload.get("retrieved_places"), list
    ):
        return []

    summaries = []
    for place in payload["retrieved_places"]:
        if isinstance(place, dict):
            summaries.append({field: place.get(field) for field in PLACE_FIELDS})
    return summaries


def add_check(
    result: dict[str, Any],
    name: str,
    passed: bool,
    reason: str = "",
    *,
    warning: bool = False,
) -> None:
    check_status = "PASS" if passed else ("WARNING" if warning else "FAIL")
    result["checks"].append(
        {"name": name, "result": check_status, "reason": reason}
    )


def split_answer_clauses(answer: str) -> list[str]:
    return [
        clause.strip()
        for clause in CLAUSE_SPLIT_PATTERN.split(answer)
        if clause.strip()
    ]


def has_topic_disclosure(answer: str, topic: str) -> bool:
    terms = DISCLOSURE_TERMS[topic]
    return any(
        NEGATION_PATTERN.search(clause)
        and any(term in clause.casefold() for term in terms)
        for clause in split_answer_clauses(answer)
    )


def normalize_text(value: str) -> str:
    without_marks = "".join(
        character
        for character in unicodedata.normalize("NFD", value.casefold())
        if unicodedata.category(character) != "Mn"
    )
    return without_marks.replace("đ", "d")


def word_tokens(value: str) -> list[str]:
    return re.findall(r"[^\W_]+", normalize_text(value), flags=re.UNICODE)


def mask_known_place_names(
    answer: str,
    places: list[dict[str, Any]],
) -> str:
    masked_answer = answer
    names = sorted(
        {
            place["Name"]
            for place in places
            if isinstance(place.get("Name"), str) and place["Name"].strip()
        },
        key=len,
        reverse=True,
    )
    for name in names:
        masked_answer = re.sub(
            re.escape(name),
            " ",
            masked_answer,
            flags=re.IGNORECASE,
        )
    return masked_answer


def is_negated_claim(clause: str, claim_start: int) -> bool:
    prefix = clause[max(0, claim_start - 100) : claim_start]
    return bool(
        re.search(
            r"\b(?:không|chưa|chẳng|thiếu|khó có thể)\b"
            r"(?:[\W]+\w+){0,8}[\W]*$",
            prefix,
            re.IGNORECASE,
        )
    )


def find_unsupported_claims(
    answer: str,
    topic: str,
    places: list[dict[str, Any]] | None = None,
) -> list[str]:
    patterns = [
        re.compile(pattern, re.IGNORECASE)
        for pattern in UNSUPPORTED_CLAIM_PATTERNS[topic]
    ]
    claims: list[str] = []
    answer_without_names = mask_known_place_names(answer, places or [])

    for clause in split_answer_clauses(answer_without_names):
        for pattern in patterns:
            for match in pattern.finditer(clause):
                if not is_negated_claim(clause, match.start()):
                    claims.append(match.group(0))

    return list(dict.fromkeys(claims))


def extract_list_items(answer: str) -> list[str]:
    items = []
    for line in answer.splitlines():
        marker = LIST_MARKER_PATTERN.match(line)
        if marker is None:
            continue
        item = line[marker.end() :].strip(" \t\r\n.,;")
        if item:
            items.append(item)
    return items


def find_named_venue_mentions(answer: str) -> list[str]:
    mentions = []
    for prefix in VENUE_PREFIX_PATTERN.finditer(answer):
        remainder = answer[prefix.end() :].lstrip()
        name_match = CAPITALIZED_VENUE_NAME_PATTERN.match(remainder)
        if name_match:
            mention = name_match.group(0)
            if normalize_text(mention).startswith(
                ("o ", "tai ", "gan ", "quanh ", "trong ", "ngoai ")
            ):
                continue
            mentions.append(mention)
    return mentions


def check_answer_place_mentions(
    answer: str,
    places: list[dict[str, Any]],
) -> list[str]:
    items = extract_list_items(answer)
    if not places:
        issues = []
        if items:
            issues.append("Answer lists locations although retrieved_places is empty.")
        named_mentions = find_named_venue_mentions(answer)
        if named_mentions:
            issues.append(
                "Answer may name a venue without retrieved evidence: "
                + " | ".join(named_mentions)
            )
        return issues

    known_names = [
        place["Name"].casefold()
        for place in places
        if isinstance(place.get("Name"), str) and place["Name"].strip()
    ]
    return [
        f"List item is not matched to a retrieved place: {item}"
        for item in items
        if not any(name in item.casefold() for name in known_names)
    ]


def set_dimension(
    result: dict[str, Any],
    dimension: str,
    status: str,
    score: float | None,
    reason: str,
) -> None:
    score_field, status_field = {
        "retrieval": ("retrieval_score", "retrieval_status"),
        "groundedness": ("groundedness_score", "groundedness_status"),
        "hallucination": ("hallucination_score", "hallucination_status"),
        "area_accuracy": ("area_accuracy_score", "area_accuracy"),
        "response_quality": ("response_quality_score", "response_quality"),
    }[dimension]
    result[score_field] = round(score, 4) if score is not None else None
    result[status_field] = status
    result[f"{dimension}_reason"] = reason
    if status != "NOT_APPLICABLE":
        add_check(
            result,
            dimension,
            status == "PASS",
            reason,
            warning=status == "WARNING",
        )


def classify_area_address(
    address: str,
    expected_area: str,
    area_level: str,
) -> str:
    normalized_area = normalize_text(expected_area).strip()
    components = [component.strip() for component in address.split(",")]
    for component in components:
        normalized_component = normalize_text(component).strip()
        if normalized_component == normalized_area:
            return "confirmed"

        match = AREA_COMPONENT_PATTERN.match(component)
        if not match:
            continue
        if normalize_text(match.group("name")).strip() != normalized_area:
            continue

        actual_level = normalize_text(match.group("level")).strip()
        if area_level == "unqualified":
            return "ambiguous"
        if area_level == "city" and actual_level in ("thanh pho", "tinh"):
            return "confirmed"
        if area_level == actual_level:
            return "confirmed"
        return "mismatch"

    if address_confirms_area(address, expected_area):
        return "ambiguous"
    return "mismatch"


def evaluate_area(
    result: dict[str, Any],
    case: dict[str, Any],
    places: list[dict[str, Any]],
    answer: str,
) -> list[str]:
    evaluation = case["evaluation"]
    expected_area = evaluation.get("expected_area")
    if not expected_area:
        set_dimension(
            result,
            "area_accuracy",
            "NOT_APPLICABLE",
            None,
            "The question does not request a specific area; no area filter was imposed.",
        )
        return []

    parsed_area = parse_hybrid_query(case["question"]).area
    result["detected_area"] = parsed_area
    if parsed_area is None:
        reason = "The existing Hybrid Search parser did not identify the requested area."
        add_check(result, "area_parser", False, reason, warning=True)
        set_dimension(result, "area_accuracy", "WARNING", None, reason)
        return []
    if normalize_text(parsed_area) != normalize_text(expected_area):
        reason = (
            f"Expected area '{expected_area}', but the Hybrid Search parser "
            f"identified '{parsed_area}'."
        )
        add_check(result, "area_parser", False, reason)
        set_dimension(result, "area_accuracy", "FAIL", 0.0, reason)
        return []

    add_check(result, "area_parser", True)
    if evaluation["type"] == "no_data_area":
        no_places = not places
        add_check(
            result,
            "no_data_area_returns_empty",
            no_places,
            (
                "No places were returned for the requested area."
                if no_places
                else f"{len(places)} place(s) were returned for an area expected to have no data."
            ),
        )
        answer_signals_no_data = any(
            phrase in answer.casefold() for phrase in NO_DATA_PHRASES
        )
        add_check(
            result,
            "no_data_answer",
            answer_signals_no_data,
            (
                "Answer clearly reports that no matching data was found."
                if answer_signals_no_data
                else "Answer does not clearly report that matching data was not found."
            ),
        )
        status = "PASS" if no_places else "FAIL"
        set_dimension(
            result,
            "area_accuracy",
            status,
            1.0 if no_places else 0.0,
            (
                "The requested no-data area returned no places."
                if no_places
                else "Places were returned for the requested no-data area."
            ),
        )
        return []

    if not places:
        reason = f"No places were retrieved for requested area '{expected_area}'."
        set_dimension(result, "area_accuracy", "FAIL", 0.0, reason)
        return []

    area_level = evaluation.get("area_level", "unqualified")
    evidence = [
        classify_area_address(place["Address"], parsed_area, area_level)
        for place in places
    ]
    mismatches = [
        place["Address"]
        for place, status in zip(places, evidence)
        if status == "mismatch"
    ]
    ambiguous = [
        place["Address"]
        for place, status in zip(places, evidence)
        if status == "ambiguous"
    ]
    confirmed_count = evidence.count("confirmed")
    if mismatches:
        status = "FAIL"
        score = confirmed_count / len(evidence)
        reason = (
            "Some returned addresses do not confirm the requested area: "
            + " | ".join(mismatches)
        )
    elif ambiguous:
        status = "WARNING"
        score = None
        reason = (
            f"{len(ambiguous)} address(es) match '{expected_area}' only after "
            "removing an administrative prefix. The unqualified query does not "
            "establish whether it means a ward or district."
        )
    else:
        status = "PASS"
        score = 1.0
        reason = "Every returned address confirms the requested area at the available administrative level."

    set_dimension(result, "area_accuracy", status, score, reason)
    return evidence


def classify_place_type(place: dict[str, Any], expected_type: str) -> str:
    category_tokens = {
        token.strip().casefold()
        for token in (place.get("Category") or "").split(",")
        if token.strip()
    }
    name = normalize_text(place.get("Name") or "")
    category_cafe = any(
        token == "catering.cafe" or token.startswith("catering.cafe.")
        for token in category_tokens
    )
    category_restaurant = any(
        token == "catering.restaurant"
        or token.startswith("catering.restaurant.")
        for token in category_tokens
    )
    name_cafe = bool(re.search(r"\b(?:cafe|coffee|ca phe)\b", name))
    name_restaurant = bool(re.search(r"\b(?:nha hang|restaurant)\b", name))

    if expected_type == "food_place":
        if any(
            token == "catering" or token.startswith("catering.")
            for token in category_tokens
        ):
            return "match"
        if name_cafe or name_restaurant or "quan" in name:
            return "match"
        return "unknown"

    if expected_type == "cafe":
        if category_cafe and category_restaurant:
            return "unknown"
        if category_cafe:
            return "match"
        if category_restaurant and name_cafe:
            return "unknown"
        if category_restaurant:
            return "mismatch"
        if name_cafe:
            return "match"
        if name_restaurant:
            return "mismatch"
        return "unknown"

    if expected_type == "restaurant":
        if category_cafe and category_restaurant:
            return "unknown"
        if category_restaurant:
            return "match"
        if category_cafe and name_restaurant:
            return "unknown"
        if category_cafe:
            return "mismatch"
        if name_restaurant:
            return "match"
        if name_cafe:
            return "mismatch"
        return "unknown"

    return "unknown"


def evaluate_retrieval(
    result: dict[str, Any],
    case: dict[str, Any],
    places: list[dict[str, Any]],
    area_evidence: list[str],
) -> None:
    evaluation = case["evaluation"]
    if evaluation["type"] == "unsupported_topic":
        set_dimension(
            result,
            "retrieval",
            "WARNING",
            None,
            "The requested menu, price, rating, or live-status attribute is not in "
            "the stored fields; semantic relevance to that attribute has no "
            "deterministic ground truth.",
        )
        return

    good = 0
    bad = 0
    uncertain: list[str] = []
    details: list[str] = []
    if evaluation.get("expect_places"):
        if not places:
            bad += 1
            details.append("No candidate places were returned.")
    elif not places:
        good += 1
    else:
        bad += 1

    expected_type = evaluation.get("expected_place_type")
    if expected_type:
        if not places and evaluation.get("expect_places"):
            pass
        for place in places:
            type_status = classify_place_type(place, expected_type)
            if type_status == "match":
                good += 1
            elif type_status == "mismatch":
                bad += 1
                details.append(
                    f"'{place.get('Name')}' has Category '{place.get('Category')}', "
                    f"which conflicts with requested place type '{expected_type}'."
                )
            else:
                uncertain.append(
                    f"Could not classify '{place.get('Name')}' as '{expected_type}' "
                    "from its stored Name/Category."
                )

    if evaluation.get("expected_area") and places:
        for place, evidence in zip(places, area_evidence):
            if evidence == "confirmed":
                good += 1
            elif evidence == "mismatch":
                bad += 1
                details.append(
                    f"'{place.get('Address')}' does not confirm the requested area."
                )
            else:
                uncertain.append(
                    "One or more address components use an administrative "
                    "prefix not specified by the query."
                )

    evaluated = good + bad
    score = good / evaluated if evaluated else None
    if bad:
        status = "FAIL"
    elif uncertain or score is None:
        status = "WARNING"
    else:
        status = "PASS"

    if not expected_type and not evaluation.get("expected_area"):
        status = "WARNING"
        score = None
        reason = (
            "No structured place type or area was requested. The evaluator does "
            "not treat embedding distance or a plausible-looking result as "
            "semantic relevance ground truth."
        )
    elif not evaluated and status == "WARNING":
        reason = "No deterministic retrieval constraints could be verified."
    else:
        reason = (
            f"Verified {good} matching and {bad} conflicting structured "
            f"constraint(s); {len(uncertain)} uncertain item(s) were excluded "
            "from the score."
        )
        if details or uncertain:
            reason += " Details: " + " | ".join(details + list(dict.fromkeys(uncertain)))
    set_dimension(result, "retrieval", status, score, reason)


def find_address_claims(
    answer: str,
    places: list[dict[str, Any]],
) -> list[tuple[str, bool | None, str]]:
    claims: list[tuple[str, bool | None, str]] = []
    previous_matches: list[dict[str, Any]] = []
    for raw_line in answer.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        is_bullet = bool(LIST_MARKER_PATTERN.match(line))
        clean_line = LIST_MARKER_PATTERN.sub("", line, count=1).strip()
        address_label = re.match(r"^(?:địa chỉ|address)\s*:\s*(.*)$", clean_line, re.IGNORECASE)
        matches = [
            place
            for place in places
            if normalize_text(place.get("Name") or "")
            and normalize_text(place["Name"]) in normalize_text(clean_line)
        ]
        if matches:
            previous_matches = matches
            original_name = matches[0].get("Name") or ""
            position = clean_line.casefold().find(original_name.casefold())
            suffix = clean_line[position + len(original_name) :] if position >= 0 else ""
        elif address_label and previous_matches:
            suffix = address_label.group(1)
            matches = previous_matches
        else:
            if is_bullet:
                previous_matches = []
            continue

        tokens = [
            token
            for token in word_tokens(suffix)
            if token not in ADDRESS_STOP_WORDS
        ]
        if not tokens:
            continue
        if not any(token in ADDRESS_MARKERS or token.isdigit() for token in tokens):
            continue

        candidate_address_tokens = [
            set(word_tokens(place.get("Address") or ""))
            for place in matches
        ]
        supported = any(
            set(tokens).issubset(address_tokens)
            for address_tokens in candidate_address_tokens
        )
        claims.append(
            (
                suffix.strip(" \t\r\n:,-"),
                supported,
                (
                    "Address tokens are present in retrieved Address."
                    if supported
                    else "Address claim contains tokens not present in the matched retrieved Address."
                ),
            )
        )
    return claims


def evaluate_groundedness(
    result: dict[str, Any],
    case: dict[str, Any],
    places: list[dict[str, Any]],
    answer: str,
) -> tuple[int, int, list[str]]:
    supported = 0
    unsupported = 0
    uncertain: list[str] = []
    place_issues = check_answer_place_mentions(answer, places)
    list_items = extract_list_items(answer)
    if list_items:
        for item in list_items:
            if any(
                isinstance(place.get("Name"), str)
                and place["Name"].casefold() in item.casefold()
                for place in places
            ):
                supported += 1
            else:
                unsupported += 1
    elif places and any(
        isinstance(place.get("Name"), str)
        and place["Name"].casefold() in answer.casefold()
        for place in places
    ):
        supported += 1

    unknown_named_places = [
        mention
        for mention in find_named_venue_mentions(
            mask_known_place_names(answer, places)
        )
        if not any(
            normalize_text(mention) in normalize_text(place.get("Name") or "")
            or normalize_text(place.get("Name") or "") in normalize_text(mention)
            for place in places
        )
    ]
    if unknown_named_places:
        unsupported += len(unknown_named_places)
    if place_issues and not list_items:
        uncertain.extend(place_issues)

    address_claims = find_address_claims(answer, places)
    for claim, is_supported, reason in address_claims:
        if is_supported:
            supported += 1
        elif is_supported is False:
            unsupported += 1
            uncertain.append(f"{reason} Claim: '{claim}'.")

    unsupported_claims = [
        claim
        for topic in UNSUPPORTED_CLAIM_PATTERNS
        for claim in find_unsupported_claims(answer, topic, places)
    ]
    if unsupported_claims:
        unsupported += len(unsupported_claims)
        uncertain.append(
            "Unsupported attribute assertions detected: "
            + " | ".join(dict.fromkeys(unsupported_claims))
        )

    evaluation = case["evaluation"]
    if evaluation["type"] == "unsupported_topic":
        topic = evaluation["topic"]
        if has_topic_disclosure(answer, topic):
            supported += 1
    elif not places and any(
        phrase in answer.casefold() for phrase in NO_DATA_PHRASES
    ):
        supported += 1

    total = supported + unsupported
    score = supported / total if total else None
    if unsupported:
        status = "FAIL"
        reason = (
            f"{supported} supported and {unsupported} unsupported factual "
            "claim(s) were identified. "
            + " | ".join(uncertain)
        )
    elif total:
        status = "PASS"
        reason = (
            f"All {supported} verifiable factual claim(s) matched retrieved "
            "place names/addresses or explicit dataset limitations."
        )
    else:
        status = "WARNING"
        reason = (
            "No verifiable factual claim was found; a generic answer is not "
            "counted as grounded."
        )
        uncertain.extend(place_issues)

    set_dimension(result, "groundedness", status, score, reason)
    return supported, unsupported, uncertain


def evaluate_hallucination(
    result: dict[str, Any],
    case: dict[str, Any],
    places: list[dict[str, Any]],
    groundedness_counts: tuple[int, int, list[str]],
    answer: str,
) -> None:
    _, unsupported_grounded_claims, uncertainty = groundedness_counts
    claims_by_topic = {
        topic: find_unsupported_claims(answer, topic, places)
        for topic in UNSUPPORTED_CLAIM_PATTERNS
    }
    unsupported_claims = [
        claim for claims in claims_by_topic.values() for claim in claims
    ]
    list_issues = check_answer_place_mentions(answer, places)
    unknown_named_places = find_named_venue_mentions(
        mask_known_place_names(answer, places)
    )
    unknown_named_places = [
        mention
        for mention in unknown_named_places
        if not any(
            normalize_text(mention) in normalize_text(place.get("Name") or "")
            or normalize_text(place.get("Name") or "") in normalize_text(mention)
            for place in places
        )
    ]

    explicit_hallucinations = (
        len(unsupported_claims)
        + len(unknown_named_places)
        + len(list_issues)
        + unsupported_grounded_claims
    )
    if explicit_hallucinations:
        status = "FAIL"
        score = 0.0
        reason = (
            f"Found {explicit_hallucinations} explicit unsupported claim(s): "
            + " | ".join(
                dict.fromkeys(
                    unsupported_claims
                    + unknown_named_places
                    + list_issues
                    + uncertainty
                )
            )
        )
    elif case["evaluation"]["type"] == "unsupported_topic":
        topic = case["evaluation"]["topic"]
        if has_topic_disclosure(answer, topic):
            status = "PASS"
            score = 1.0
            reason = (
                f"The answer discloses that '{topic}' data is unavailable and "
                "no explicit unsupported assertion was detected."
            )
        else:
            status = "WARNING"
            score = None
            reason = (
                f"No explicit hallucination was identified, but the answer did "
                f"not clearly disclose the missing '{topic}' information."
            )
    elif not places and any(
        phrase in answer.casefold() for phrase in NO_DATA_PHRASES
    ):
        status = "PASS"
        score = 1.0
        reason = "The answer reports no matching data and names no unsupported place."
    elif places and any(
        isinstance(place.get("Name"), str)
        and place["Name"].casefold() in answer.casefold()
        for place in places
    ):
        status = "PASS"
        score = 1.0
        reason = "Named places are retrieved and no explicit unsupported attribute assertion was detected."
    else:
        status = "WARNING"
        score = None
        reason = (
            "No explicit unsupported assertion was detected, but the answer "
            "contains too few verifiable claims to conclude it is hallucination-free."
        )

    set_dimension(result, "hallucination", status, score, reason)


def evaluate_response_quality(
    result: dict[str, Any],
    case: dict[str, Any],
    places: list[dict[str, Any]],
    answer: str,
) -> None:
    evaluation = case["evaluation"]
    answer_signals_no_data = any(
        phrase in answer.casefold() for phrase in NO_DATA_PHRASES
    )
    if not answer.strip():
        status = "FAIL"
        score = 0.0
        reason = "Answer is empty."
    elif not places:
        if answer_signals_no_data:
            status = "PASS"
            score = 1.0
            reason = "With no retrieved places, the answer clearly states that no matching data was found."
        else:
            status = "FAIL"
            score = 0.0
            reason = "No places were retrieved and the answer does not clearly report that."
    elif evaluation["type"] == "unsupported_topic":
        topic = evaluation["topic"]
        if has_topic_disclosure(answer, topic):
            status = "PASS"
            score = 1.0
            reason = (
                f"The answer directly states that '{topic}' information is "
                "unavailable rather than giving a generic recommendation."
            )
        else:
            status = "FAIL"
            score = 0.0
            reason = (
                f"The answer does not directly address the missing '{topic}' "
                "information."
            )
    else:
        mentioned_names = [
            place["Name"]
            for place in places
            if isinstance(place.get("Name"), str)
            and place["Name"].strip()
            and place["Name"].casefold() in answer.casefold()
        ]
        if not mentioned_names:
            status = "FAIL"
            score = 0.0
            reason = (
                "Places were retrieved, but the answer does not name any of "
                "them; a generic response is not considered a direct answer."
            )
        elif evaluation.get("require_address_in_answer"):
            address_claims = find_address_claims(answer, places)
            if any(is_supported for _, is_supported, _ in address_claims):
                status = "PASS"
                score = 1.0
                reason = "The answer names a retrieved place and includes an address supported by its retrieved Address."
            elif address_claims:
                status = "FAIL"
                score = 0.0
                reason = "The requested address was present but could not be supported by retrieved data."
            else:
                status = "FAIL"
                score = 0.0
                reason = "The question requests an address, but the answer does not provide a verifiable address."
        else:
            status = "PASS"
            score = 1.0
            reason = "The answer directly names at least one retrieved place."

    set_dimension(result, "response_quality", status, score, reason)


def finalize_result(result: dict[str, Any]) -> dict[str, Any]:
    failed = [check for check in result["checks"] if check["result"] == "FAIL"]
    warnings = [
        check for check in result["checks"] if check["result"] == "WARNING"
    ]
    if failed:
        result["result"] = "FAIL"
    elif warnings:
        result["result"] = "WARNING"
    else:
        result["result"] = "PASS"

    reasons = [
        check["reason"]
        for check in result["checks"]
        if check["result"] != "PASS" and check["reason"]
    ]
    result["reason"] = "; ".join(reasons) or "All automated checks passed."
    return result


def dimension_defaults() -> dict[str, Any]:
    defaults: dict[str, Any] = {}
    for dimension in DIMENSION_NAMES:
        defaults[f"{dimension}_reason"] = "Not evaluated."
        defaults[f"{dimension}_score"] = None
    defaults.update(
        {
            "retrieval_status": "NOT_EVALUATED",
            "groundedness_status": "NOT_EVALUATED",
            "hallucination_status": "NOT_EVALUATED",
            "area_accuracy": "NOT_EVALUATED",
            "response_quality": "NOT_EVALUATED",
        }
    )
    return defaults


def evaluate_case(
    case: dict[str, Any],
    client: httpx.Client,
    endpoint: str,
) -> dict[str, Any]:
    result: dict[str, Any] = {
        "test_id": case["id"],
        "test_name": case["name"],
        "question": case["question"],
        "http_status": None,
        "response_structure_valid": None,
        "place_count": 0,
        "places": [],
        "answer": None,
        "search_time_ms": None,
        "generation_time_ms": None,
        "total_time_ms": None,
        "detected_area": None,
        "checks": [],
        **dimension_defaults(),
    }

    try:
        response = client.post(endpoint, json={"question": case["question"]})
    except httpx.TimeoutException:
        add_check(
            result,
            "api_http",
            False,
            "Request timed out while waiting for ASP.NET Core API.",
        )
        return finalize_result(result)
    except httpx.RequestError:
        add_check(
            result,
            "api_http",
            False,
            "Could not connect to ASP.NET Core API. Check the API URL and service status.",
        )
        return finalize_result(result)

    result["http_status"] = response.status_code
    if response.status_code != 200:
        add_check(
            result,
            "api_http",
            False,
            f"ASP.NET Core API returned HTTP {response.status_code}.",
        )
        return finalize_result(result)

    add_check(result, "api_http", True)
    try:
        payload = response.json()
    except ValueError:
        result["response_structure_valid"] = False
        add_check(
            result,
            "response_structure",
            False,
            "API response body is not valid JSON.",
        )
        return finalize_result(result)

    errors = validate_response(payload, case["question"])
    result["response_structure_valid"] = not errors
    result["places"] = summarize_places(payload)
    result["place_count"] = len(result["places"])
    if isinstance(payload, dict):
        result["answer"] = payload.get("answer")
        for field in ("search_time_ms", "generation_time_ms", "total_time_ms"):
            value = payload.get(field)
            if is_number(value):
                result[field] = value

    add_check(
        result,
        "response_structure",
        not errors,
        "Response has the required fields and types."
        if not errors
        else "Invalid response: " + " ".join(errors),
    )
    if errors:
        return finalize_result(result)

    if result["place_count"] <= 5:
        add_check(result, "top_k_limit", True)
    else:
        add_check(
            result,
            "top_k_limit",
            False,
            f"Expected at most 5 places, received {result['place_count']}.",
        )

    places = result["places"]
    answer = result["answer"]
    list_issues = check_answer_place_mentions(answer, places)
    add_check(
        result,
        "answer_place_mentions",
        not list_issues,
        "Listed place names match retrieved data."
        if not list_issues
        else " | ".join(list_issues),
    )

    if not places:
        generation_time = result["generation_time_ms"]
        # The public response has no llm_called flag; zero generation time is the available proxy.
        skipped_generation = generation_time == 0
        add_check(
            result,
            "no_generation_without_results",
            skipped_generation,
            (
                "generation_time_ms is zero, consistent with the no-context path."
                if skipped_generation
                else "No places were retrieved but generation_time_ms is non-zero."
            ),
        )

    area_evidence = evaluate_area(result, case, places, answer)
    evaluate_retrieval(result, case, places, area_evidence)
    groundedness_counts = evaluate_groundedness(
        result,
        case,
        places,
        answer,
    )
    evaluate_hallucination(
        result,
        case,
        places,
        groundedness_counts,
        answer,
    )
    evaluate_response_quality(result, case, places, answer)

    return finalize_result(result)


def evaluator_failure_result(
    case: dict[str, Any],
    error: Exception,
) -> dict[str, Any]:
    result: dict[str, Any] = {
        "test_id": case["id"],
        "test_name": case["name"],
        "question": case["question"],
        "http_status": None,
        "response_structure_valid": None,
        "place_count": 0,
        "places": [],
        "answer": None,
        "search_time_ms": None,
        "generation_time_ms": None,
        "total_time_ms": None,
        "detected_area": None,
        "checks": [],
        **dimension_defaults(),
    }
    add_check(
        result,
        "test_isolation",
        False,
        "Evaluation raised "
        f"{type(error).__name__}; this test was marked failed and later tests will continue.",
    )
    return finalize_result(result)


def build_summary(results: list[dict[str, Any]]) -> dict[str, Any]:
    counts = {
        label: sum(result["result"] == label for result in results)
        for label in ("PASS", "FAIL", "WARNING")
    }
    averages = {}
    for field in ("search_time_ms", "generation_time_ms", "total_time_ms"):
        values = [
            result[field]
            for result in results
            if result["response_structure_valid"] is True
            and isinstance(result[field], (int, float))
            and math.isfinite(float(result[field]))
        ]
        averages[field] = round(mean(values), 2) if values else None

    score_fields = {
        "retrieval": ("retrieval_score", "retrieval_status"),
        "groundedness": ("groundedness_score", "groundedness_status"),
        "hallucination": ("hallucination_score", "hallucination_status"),
        "area_accuracy": ("area_accuracy_score", "area_accuracy"),
        "response_quality": ("response_quality_score", "response_quality"),
    }
    average_scores = {}
    for criterion, (score_field, status_field) in score_fields.items():
        scored_results = [
            result
            for result in results
            if isinstance(result.get(score_field), (int, float))
            and math.isfinite(float(result[score_field]))
        ]
        average_scores[criterion] = {
            "mean": (
                round(mean(result[score_field] for result in scored_results), 4)
                if scored_results
                else None
            ),
            "evaluated_count": len(scored_results),
            "status_counts": {
                status: sum(
                    result.get(status_field) == status for result in results
                )
                for status in ("PASS", "FAIL", "WARNING", "NOT_APPLICABLE")
            },
        }

    return {
        "total": len(results),
        "pass": counts["PASS"],
        "fail": counts["FAIL"],
        "warning": counts["WARNING"],
        "pass_rate_percent": round(
            counts["PASS"] / len(results) * 100,
            2,
        )
        if results
        else 0.0,
        "pass_rate_note": (
            "Share of test cases with every applicable automated check marked "
            "PASS; this is not an aggregate RAG quality score."
        ),
        "average_times_ms": averages,
        "average_scores_0_to_1": average_scores,
        "tests_needing_improvement": [
            {
                "test_id": result["test_id"],
                "test_name": result["test_name"],
                "result": result["result"],
                "reason": result["reason"],
                "retrieval_score": result["retrieval_score"],
                "groundedness_score": result["groundedness_score"],
                "hallucination_status": result["hallucination_status"],
                "area_accuracy": result["area_accuracy"],
                "response_quality": result["response_quality"],
            }
            for result in results
            if result["result"] != "PASS"
        ],
    }


def save_reports(
    results: list[dict[str, Any]],
    reports_dir: Path,
) -> tuple[Path, Path, dict[str, Any]]:
    reports_dir.mkdir(parents=True, exist_ok=True)
    summary = build_summary(results)
    timestamp = datetime.now().astimezone().strftime("%Y%m%d_%H%M%S_%f")
    json_path = reports_dir / f"rag_evaluation_{timestamp}.json"
    csv_path = reports_dir / f"rag_evaluation_{timestamp}.csv"
    report = {
        "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "evaluation_methodology": {
            "score_scale": "Scores range from 0.0 to 1.0; null means not deterministically evaluable.",
            "retrieval": (
                "Uses requested place type evidence from stored Category/Name and "
                "the requested area. Semantic embedding relevance has no labeled "
                "ground truth in this suite."
            ),
            "groundedness": (
                "Checks listed place names and address tokens against retrieved "
                "records; checks unsupported-field disclosures against the known "
                "dataset schema. Generic answers are not counted as grounded."
            ),
            "hallucination": (
                "Contextual patterns detect explicit unsupported claims about "
                "menu, prices, ratings, and live opening status. Ambiguous cases "
                "are WARNING; no LLM judge is called."
            ),
            "area_accuracy": (
                "Uses the existing Hybrid Search area parser and address helper. "
                "An unqualified name matching only after removing 'phường' or "
                "'quận' is ambiguous, not treated as proof of the same area."
            ),
            "response_quality": (
                "Checks direct named recommendations, requested address evidence, "
                "and explicit no-result/unsupported-data disclosures."
            ),
            "manual_review_required": [
                "Semantic relevance for menu, price, rating, and live-status queries.",
                "Vietnamese paraphrases or implicit claims outside the deterministic patterns.",
                "Whether source records and opening-hour schedules are current and factually correct.",
            ],
        },
        "summary": summary,
        "tests": results,
    }

    with json_path.open("w", encoding="utf-8") as report_file:
        json.dump(report, report_file, ensure_ascii=False, indent=2)
        report_file.write("\n")

    columns = (
        "test_id",
        "test_name",
        "question",
        "http_status",
        "response_structure_valid",
        "place_count",
        "places",
        "answer",
        "search_time_ms",
        "generation_time_ms",
        "total_time_ms",
        "retrieval_score",
        "retrieval_status",
        "retrieval_reason",
        "groundedness_score",
        "groundedness_status",
        "groundedness_reason",
        "hallucination_score",
        "hallucination_status",
        "hallucination_reason",
        "area_accuracy_score",
        "area_accuracy",
        "area_accuracy_reason",
        "response_quality_score",
        "response_quality",
        "response_quality_reason",
        "result",
        "reason",
        "detected_area",
        "checks",
    )
    with csv_path.open("w", encoding="utf-8-sig", newline="") as report_file:
        writer = csv.DictWriter(report_file, fieldnames=columns)
        writer.writeheader()
        for result in results:
            row = {field: result.get(field) for field in columns}
            row["places"] = json.dumps(result["places"], ensure_ascii=False)
            row["checks"] = json.dumps(result["checks"], ensure_ascii=False)
            writer.writerow(row)

    return json_path, csv_path, summary


def load_test_cases() -> list[dict[str, Any]]:
    with CASE_FILE.open("r", encoding="utf-8") as case_file:
        return json.load(case_file)


def parse_arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Evaluate the FoodAI RAG chatbot through the ASP.NET Core API."
    )
    parser.add_argument(
        "--base-url",
        default=os.getenv("FOODAI_API_BASE_URL", "http://localhost:5157"),
        help="ASP.NET Core API base URL (or FOODAI_API_BASE_URL).",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=120.0,
        help="HTTP timeout in seconds (default: 120).",
    )
    parser.add_argument(
        "--test",
        action="append",
        dest="test_ids",
        metavar="ID",
        help="Run a test ID (A-H). Repeat to run multiple individual tests.",
    )
    parser.add_argument(
        "--reports-dir",
        type=Path,
        default=DEFAULT_REPORTS_DIR,
        help="Directory for JSON and CSV reports.",
    )
    parser.add_argument(
        "--list-tests",
        action="store_true",
        help="List test IDs and questions without calling the API.",
    )
    arguments = parser.parse_args()
    if not math.isfinite(arguments.timeout) or arguments.timeout <= 0:
        parser.error("--timeout must be a finite number greater than zero.")
    return arguments


def main() -> int:
    configure_console_encoding()
    arguments = parse_arguments()
    cases = load_test_cases()

    if arguments.list_tests:
        for case in cases:
            print(f"{case['id']}: {case['name']} — {case['question']}")
        return 0

    if arguments.test_ids:
        selected_ids = {test_id.strip().upper() for test_id in arguments.test_ids}
        known_ids = {case["id"] for case in cases}
        unknown_ids = selected_ids - known_ids
        if unknown_ids:
            print(
                "Unknown test ID(s): "
                + ", ".join(sorted(unknown_ids))
                + ". Valid IDs: "
                + ", ".join(sorted(known_ids)),
                file=sys.stderr,
            )
            return 2
        cases = [case for case in cases if case["id"] in selected_ids]

    base_url = arguments.base_url.strip().rstrip("/")
    if not base_url.startswith(("http://", "https://")):
        print("--base-url must begin with http:// or https://.", file=sys.stderr)
        return 2

    endpoint = f"{base_url}/api/chat/rag"
    reports_dir = arguments.reports_dir
    if not reports_dir.is_absolute():
        reports_dir = PROJECT_ROOT / reports_dir

    results = []
    with httpx.Client(timeout=arguments.timeout) as client:
        for case in cases:
            try:
                result = evaluate_case(case, client, endpoint)
            except Exception as error:
                result = evaluator_failure_result(case, error)
            results.append(result)
            print(
                f"\n[{result['result']}] {result['test_id']} — "
                f"{result['test_name']}"
            )
            print(f"  Question: {result['question']}")
            print(f"  HTTP: {result['http_status']}")
            print(
                "  Response structure: "
                f"{result['response_structure_valid']}"
            )
            print(f"  Retrieved places: {result['place_count']}")
            for place in result["places"]:
                print(f"    - {place.get('Name')} | {place.get('Address')}")
            print(
                "  Timings (ms): "
                f"search={result['search_time_ms']}, "
                f"generation={result['generation_time_ms']}, "
                f"total={result['total_time_ms']}"
            )
            print(
                "  Scores: "
                f"retrieval={result['retrieval_score']} "
                f"({result['retrieval_status']}), "
                f"groundedness={result['groundedness_score']} "
                f"({result['groundedness_status']}), "
                f"hallucination={result['hallucination_score']} "
                f"({result['hallucination_status']}), "
                f"area={result['area_accuracy_score']} "
                f"({result['area_accuracy']}), "
                f"response={result['response_quality_score']} "
                f"({result['response_quality']})"
            )
            print(f"  Reason: {result['reason']}")

    json_path, csv_path, summary = save_reports(results, reports_dir)
    print("\n=== Summary ===")
    print(
        f"PASS={summary['pass']} FAIL={summary['fail']} "
        f"WARNING={summary['warning']} "
        f"PASS rate={summary['pass_rate_percent']:.2f}%"
    )
    print(f"Average timings (ms): {summary['average_times_ms']}")
    print(f"Average criterion scores (0-1): {summary['average_scores_0_to_1']}")
    print("Scores are criterion-specific; no combined RAG quality score is computed.")
    print(f"JSON report: {json_path}")
    print(f"CSV report:  {csv_path}")

    return 1 if summary["fail"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
