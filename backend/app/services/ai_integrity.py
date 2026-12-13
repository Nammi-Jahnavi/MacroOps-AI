import re


UUID_PATTERN = re.compile(
    r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
    r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"
)
TIMESTAMP_PATTERN = re.compile(
    r"\b\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}"
    r"(?:[.,]\d+)?(?:Z|[+-]\d{2}:?\d{2})?\b"
)
DATE_PATTERN = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
STATUS_PATTERN = re.compile(
    r"\b("
    r"PICK|PACK|PENDING|PLACED|IN_PROGRESS|ASSIGNED|DISPATCHED|"
    r"IN_TRANSIT|DELIVERED|COMPLETED|RESOLVED|NOT_STARTED|"
    r"AVAILABLE|BUSY|UNAVAILABLE|"
    r"SLA|BREACHED|AT_RISK|ON_TIME|OPEN"
    r")\b"
)
NUMBER_PATTERN = re.compile(r"(?<![\w])[-+]?\d+(?:\.\d+)?(?![\w])")
ORDER_NUMBER_PATTERN = re.compile(
    r"\b(?:SYN-ORD-[A-Z0-9-]+|ORD-[A-Z0-9-]+|SLA-TEST-[A-Z0-9-]+|"
    r"PARTNER-TEST-ORDER-[A-Z0-9-]+)\b",
    re.IGNORECASE,
)
GENERIC_ORDER_NUMBER_PATTERN = re.compile(
    r"\b[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+\b",
    re.IGNORECASE,
)
QUANTITY_PATTERN = re.compile(
    r"\b(?:quantity|qty|units?|items?|pieces?)\b\s*(?:[:=]|\bis\b|\bof\b)?\s*[-+]?\d+(?:\.\d+)?",
    re.IGNORECASE,
)


def generated_narrative_preserves_facts(answer: str, canonical_context: str) -> bool:
    if not isinstance(answer, str) or not answer.strip():
        return False

    canonical_uuids = set(UUID_PATTERN.findall(canonical_context))
    answer_uuids = set(UUID_PATTERN.findall(answer))
    if not answer_uuids.issubset(canonical_uuids):
        return False

    canonical_order_numbers = set(
        value.upper()
        for value in (
            ORDER_NUMBER_PATTERN.findall(canonical_context)
            + GENERIC_ORDER_NUMBER_PATTERN.findall(canonical_context)
        )
    )
    answer_order_numbers = set(
        value.upper()
        for value in (
            ORDER_NUMBER_PATTERN.findall(answer)
            + GENERIC_ORDER_NUMBER_PATTERN.findall(answer)
        )
    )
    if not answer_order_numbers.issubset(canonical_order_numbers):
        return False

    canonical_timestamps = set(TIMESTAMP_PATTERN.findall(canonical_context))
    answer_timestamps = set(TIMESTAMP_PATTERN.findall(answer))
    if not answer_timestamps.issubset(canonical_timestamps):
        return False

    canonical_dates = set(DATE_PATTERN.findall(canonical_context))
    answer_dates = set(DATE_PATTERN.findall(answer))
    if not answer_dates.issubset(canonical_dates):
        return False

    canonical_statuses = set(STATUS_PATTERN.findall(canonical_context))
    answer_statuses = set(STATUS_PATTERN.findall(answer))
    if not answer_statuses.issubset(canonical_statuses):
        return False

    canonical_quantities = {
        number
        for match in QUANTITY_PATTERN.findall(canonical_context)
        for number in NUMBER_PATTERN.findall(match)
    }
    answer_quantities = {
        number
        for match in QUANTITY_PATTERN.findall(answer)
        for number in NUMBER_PATTERN.findall(match)
    }
    if answer_quantities and not answer_quantities.issubset(canonical_quantities):
        return False

    canonical_numbers = set(NUMBER_PATTERN.findall(canonical_context))
    answer_numbers = set(NUMBER_PATTERN.findall(answer))
    if not answer_numbers.issubset(canonical_numbers):
        return False

    return True


def integrity_failure_reasons(answer: str, canonical_context: str) -> list[str]:
    """Return safe, non-secret diagnostics for integrity failures."""
    if not isinstance(answer, str) or not answer.strip():
        return ["empty answer"]

    reasons: list[str] = []
    canonical_uuids = set(UUID_PATTERN.findall(canonical_context))
    if not set(UUID_PATTERN.findall(answer)).issubset(canonical_uuids):
        reasons.append("UUID mismatch")

    canonical_order_numbers = set(
        value.upper()
        for value in (
            ORDER_NUMBER_PATTERN.findall(canonical_context)
            + GENERIC_ORDER_NUMBER_PATTERN.findall(canonical_context)
        )
    )
    answer_order_numbers = set(
        value.upper()
        for value in (
            ORDER_NUMBER_PATTERN.findall(answer)
            + GENERIC_ORDER_NUMBER_PATTERN.findall(answer)
        )
    )
    if not answer_order_numbers.issubset(canonical_order_numbers):
        reasons.append("order or identifier mismatch")

    canonical_timestamps = set(TIMESTAMP_PATTERN.findall(canonical_context))
    if not set(TIMESTAMP_PATTERN.findall(answer)).issubset(canonical_timestamps):
        reasons.append("timestamp mismatch")

    canonical_dates = set(DATE_PATTERN.findall(canonical_context))
    if not set(DATE_PATTERN.findall(answer)).issubset(canonical_dates):
        reasons.append("date mismatch")

    canonical_statuses = set(STATUS_PATTERN.findall(canonical_context))
    if not set(STATUS_PATTERN.findall(answer)).issubset(canonical_statuses):
        reasons.append("status mismatch")

    canonical_numbers = set(NUMBER_PATTERN.findall(canonical_context))
    if not set(NUMBER_PATTERN.findall(answer)).issubset(canonical_numbers):
        reasons.append("numeric value mismatch")

    return reasons
