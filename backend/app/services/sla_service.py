
from datetime import datetime, timezone
from math import ceil

from app.services.delivery_integrity import sla_timestamps_are_consistent


def calculate_validated_sla_status(
    *,
    promised_delivery_at: datetime | None,
    delivered_at: datetime | None,
    now: datetime | None = None,
    order_created_at: datetime | None,
    delivery_record_present: bool,
    delivery_status: object | None,
    delivery_created_at: datetime | None,
    assigned_at: datetime | None,
    dispatched_at: datetime | None,
) -> dict:
    if not sla_timestamps_are_consistent(
        promised_delivery_at=promised_delivery_at,
        order_created_at=order_created_at,
        delivery_record_present=delivery_record_present,
        delivery_status=delivery_status,
        delivery_created_at=delivery_created_at,
        assigned_at=assigned_at,
        dispatched_at=dispatched_at,
        delivered_at=delivered_at,
    ):
        return {
            "sla_status": "UNKNOWN",
            "minutes_remaining": None,
            "minutes_overdue": None,
        }
    if not isinstance(promised_delivery_at, datetime):
        return {
            "sla_status": "UNKNOWN",
            "minutes_remaining": None,
            "minutes_overdue": None,
        }

    return calculate_sla_status(
        promised_delivery_at=promised_delivery_at,
        delivered_at=delivered_at,
        now=now,
    )


def _normalize_datetime(value: datetime) -> datetime:
    """
    Treat naive database timestamps as UTC.
    Convert timezone-aware timestamps to UTC.
    """
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)

    return value.astimezone(timezone.utc)


def calculate_sla_status(
    promised_delivery_at: datetime,
    delivered_at: datetime | None = None,
    risk_window_minutes: int = 60,
    now: datetime | None = None,
) -> dict:
    """
    Calculate SLA status and time information.

    minutes_remaining:
        Positive = minutes until deadline.
        Negative = minutes overdue for an undelivered order.
        None = order has already been delivered.

    minutes_overdue:
        Positive = minutes late.
        Zero = not overdue.
    """

    promised_at = _normalize_datetime(promised_delivery_at)

    current_time = _normalize_datetime(
        now if now is not None else datetime.now(timezone.utc)
    )

    # Handle already delivered orders.
    if delivered_at is not None:
        actual_delivery_time = _normalize_datetime(delivered_at)

        difference_seconds = (
            actual_delivery_time - promised_at
        ).total_seconds()

        if difference_seconds > 0:
            overdue_minutes = ceil(difference_seconds / 60)

            return {
                "sla_status": "BREACHED",
                "minutes_remaining": None,
                "minutes_overdue": overdue_minutes,
            }

        return {
            "sla_status": "ON_TIME",
            "minutes_remaining": None,
            "minutes_overdue": 0,
        }

    # Handle orders that have not yet been delivered.
    remaining_seconds = (
        promised_at - current_time
    ).total_seconds()

    if remaining_seconds < 0:
        overdue_minutes = ceil(abs(remaining_seconds) / 60)

        return {
            "sla_status": "BREACHED",
            "minutes_remaining": -overdue_minutes,
            "minutes_overdue": overdue_minutes,
        }

    remaining_minutes = ceil(remaining_seconds / 60)

    if remaining_seconds <= risk_window_minutes * 60:
        status = "AT_RISK"
    else:
        status = "ON_TIME"

    return {
        "sla_status": status,
        "minutes_remaining": remaining_minutes,
        "minutes_overdue": 0,
    }
