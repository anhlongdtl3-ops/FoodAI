import sys
from collections import Counter

from app.services.duplicate_decisions import (
    DEFAULT_DECISIONS_PATH,
    DuplicateDecisionValidationError,
    load_duplicate_decisions,
)


def configure_console_encoding() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def main() -> int:
    configure_console_encoding()

    try:
        decisions = load_duplicate_decisions()
    except (FileNotFoundError, DuplicateDecisionValidationError) as error:
        print(f"File quyết định không hợp lệ: {error}")
        return 1

    counts = Counter(decision.status for decision in decisions)
    print(f"File hợp lệ: {DEFAULT_DECISIONS_PATH}")
    print(f"Tổng số cặp: {len(decisions)}")
    print(f"Đã xác định trùng: {counts['duplicate']}")
    print(f"Chưa xác định: {counts['undetermined']}")
    print(f"Đã xác định không trùng: {counts['not_duplicate']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
