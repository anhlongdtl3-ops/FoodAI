import json
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DECISIONS_PATH = PROJECT_ROOT / "data" / "duplicate_decisions.json"
ALLOWED_STATUSES = frozenset({"duplicate", "undetermined", "not_duplicate"})
REQUIRED_DECISION_FIELDS = frozenset(
    {"FirstId", "SecondId", "Status", "Reason"}
)


class DuplicateDecisionValidationError(ValueError):
    pass


@dataclass(frozen=True)
class DuplicateDecision:
    first_id: int
    second_id: int
    status: str
    reason: str


def validate_duplicate_decisions(document: object) -> list[DuplicateDecision]:
    if not isinstance(document, dict) or set(document) != {"decisions"}:
        raise DuplicateDecisionValidationError(
            "The JSON root must contain only a 'decisions' array."
        )

    raw_decisions = document["decisions"]
    if not isinstance(raw_decisions, list):
        raise DuplicateDecisionValidationError("'decisions' must be an array.")

    decisions: list[DuplicateDecision] = []
    seen_pairs: set[tuple[int, int]] = set()

    for index, raw_decision in enumerate(raw_decisions):
        location = f"decisions[{index}]"
        if not isinstance(raw_decision, dict):
            raise DuplicateDecisionValidationError(
                f"{location} must be an object."
            )
        if set(raw_decision) != REQUIRED_DECISION_FIELDS:
            raise DuplicateDecisionValidationError(
                f"{location} must contain exactly "
                "FirstId, SecondId, Status, and Reason."
            )

        first_id = raw_decision["FirstId"]
        second_id = raw_decision["SecondId"]
        status = raw_decision["Status"]
        reason = raw_decision["Reason"]

        if type(first_id) is not int or first_id <= 0:
            raise DuplicateDecisionValidationError(
                f"{location}.FirstId must be a positive integer."
            )
        if type(second_id) is not int or second_id <= 0:
            raise DuplicateDecisionValidationError(
                f"{location}.SecondId must be a positive integer."
            )
        if first_id == second_id:
            raise DuplicateDecisionValidationError(
                f"{location} cannot refer to the same Id twice."
            )
        if not isinstance(status, str) or status not in ALLOWED_STATUSES:
            allowed = ", ".join(sorted(ALLOWED_STATUSES))
            raise DuplicateDecisionValidationError(
                f"{location}.Status must be one of: {allowed}."
            )
        if not isinstance(reason, str) or not reason.strip():
            raise DuplicateDecisionValidationError(
                f"{location}.Reason must be a non-empty string."
            )

        pair = tuple(sorted((first_id, second_id)))
        if pair in seen_pairs:
            raise DuplicateDecisionValidationError(
                f"{location} duplicates an existing Id pair."
            )
        seen_pairs.add(pair)

        decisions.append(
            DuplicateDecision(
                first_id=first_id,
                second_id=second_id,
                status=status,
                reason=reason.strip(),
            )
        )

    return decisions


def load_duplicate_decisions(
    path: Path = DEFAULT_DECISIONS_PATH,
) -> list[DuplicateDecision]:
    try:
        with path.open("r", encoding="utf-8") as file:
            document = json.load(file)
    except FileNotFoundError as error:
        raise FileNotFoundError(
            f"Duplicate decision file not found: {path}"
        ) from error
    except json.JSONDecodeError as error:
        raise DuplicateDecisionValidationError(
            f"Invalid JSON in duplicate decision file at line {error.lineno}, "
            f"column {error.colno}."
        ) from error

    return validate_duplicate_decisions(document)
