from datetime import datetime, timezone


ORDER_STATUSES = frozenset({
    "PLACED",
    "PENDING",
    "IN_PROGRESS",
    "ASSIGNED",
    "IN_TRANSIT",
    "DELIVERED",
})
DELIVERY_STATUSES = frozenset({
    "PENDING",
    "ASSIGNED",
    "DISPATCHED",
    "IN_TRANSIT",
    "DELIVERED",
})
ACTIVE_DELIVERY_STATUSES = frozenset({
    "ASSIGNED",
    "DISPATCHED",
    "IN_TRANSIT",
})
PARTNER_AVAILABILITY_STATUSES = frozenset({
    "AVAILABLE",
    "BUSY",
    "UNAVAILABLE",
})
SLA_STATUSES = frozenset({"BREACHED", "AT_RISK", "ON_TIME"})
UNKNOWN_STATUS = "UNKNOWN"


def normalize_status(value: object, allowed: frozenset[str]) -> str:
    if isinstance(value, str):
        normalized = value.upper()
        if normalized in allowed:
            return normalized
    return UNKNOWN_STATUS


def delivery_status_matches_completion(
    delivery_status: object,
    delivered_at: datetime | None,
) -> bool:
    status = normalize_status(delivery_status, DELIVERY_STATUSES)
    if status == UNKNOWN_STATUS:
        return False
    return (status == "DELIVERED") == (delivered_at is not None)


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def sla_timestamps_are_consistent(
    *,
    promised_delivery_at: datetime | None,
    order_created_at: datetime | None,
    delivery_record_present: bool,
    delivery_status: object | None,
    delivery_created_at: datetime | None,
    assigned_at: datetime | None,
    dispatched_at: datetime | None,
    delivered_at: datetime | None,
) -> bool:
    if (
        not isinstance(promised_delivery_at, datetime)
        or not isinstance(order_created_at, datetime)
        or _utc(promised_delivery_at) <= _utc(order_created_at)
    ):
        return False

    milestones = [assigned_at, dispatched_at, delivered_at]
    if not delivery_record_present:
        return delivery_status is None and not any(
            milestone is not None for milestone in milestones
        )

    if (
        not isinstance(delivery_created_at, datetime)
        or not delivery_status_matches_completion(delivery_status, delivered_at)
    ):
        return False

    normalized_milestones = [_utc(delivery_created_at)]
    for milestone in milestones:
        if milestone is not None:
            if not isinstance(milestone, datetime):
                return False
            normalized_milestones.append(_utc(milestone))

    return normalized_milestones == sorted(normalized_milestones)
