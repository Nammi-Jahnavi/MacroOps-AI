
from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from collections import Counter
from datetime import datetime, timezone

from app.db.session import get_db
from app.models.order import Order
from app.models.delivery import Delivery
from app.models.delivery_partner import DeliveryPartner
from app.models.exception import ExceptionRecord
from app.models.inventory import Inventory
from app.services.delivery_integrity import (
    ACTIVE_DELIVERY_STATUSES,
    DELIVERY_STATUSES,
    delivery_status_matches_completion,
    normalize_status,
)
from app.services.sla_service import calculate_validated_sla_status

router = APIRouter(prefix="/api/dashboard", tags=["Dashboard"])


@router.get("/overview")
def get_dashboard_overview(db: Session = Depends(get_db)):

    total_orders = db.scalar(
        select(func.count()).select_from(Order)
    ) or 0

    pending_orders = db.scalar(
        select(func.count()).select_from(Order).where(
            Order.order_status.in_(["PLACED", "PENDING"])
        )
    ) or 0

    active_deliveries = db.scalar(
        select(func.count()).select_from(Delivery).where(
            func.upper(Delivery.delivery_status).in_(ACTIVE_DELIVERY_STATUSES),
            Delivery.delivered_at.is_(None),
        )
    ) or 0

    open_exceptions = db.scalar(
        select(func.count()).select_from(ExceptionRecord).where(
            ExceptionRecord.exception_status == "OPEN"
        )
    ) or 0

    available_partners = db.scalar(
        select(func.count()).select_from(DeliveryPartner).where(
            func.upper(DeliveryPartner.availability_status) == "AVAILABLE"
        )
    ) or 0

    inventory_records = db.scalar(
        select(func.count()).select_from(Inventory)
    ) or 0
    total_deliveries = db.scalar(
        select(func.count()).select_from(Delivery)
    ) or 0
    total_delivery_partners = db.scalar(
        select(func.count()).select_from(DeliveryPartner)
    ) or 0
    available_inventory_units = db.scalar(
        select(func.coalesce(func.sum(Inventory.available_quantity), 0))
    ) or 0
    reserved_inventory_units = db.scalar(
        select(func.coalesce(func.sum(Inventory.reserved_quantity), 0))
    ) or 0
    zero_available_inventory_records = db.scalar(
        select(func.count()).select_from(Inventory).where(
            Inventory.available_quantity == 0
        )
    ) or 0

    sla_rows = db.execute(
        select(
            Order.created_at,
            Order.promised_delivery_at,
            Delivery.delivery_status,
            Delivery.created_at,
            Delivery.assigned_at,
            Delivery.dispatched_at,
            Delivery.delivered_at,
        )
        .join(Delivery, Delivery.order_id == Order.id)
    ).all()
    sla_counts: Counter[str] = Counter()
    completed_deliveries = 0
    sla_evaluable_completed_deliveries = 0
    on_time_completed_deliveries = 0
    late_completed_deliveries = 0
    now = datetime.now(timezone.utc)
    for (
        order_created_at,
        promised_delivery_at,
        delivery_status,
        delivery_created_at,
        assigned_at,
        dispatched_at,
        delivered_at,
    ) in sla_rows:
        normalized_status = normalize_status(
            delivery_status,
            DELIVERY_STATUSES,
        )
        sla = calculate_validated_sla_status(
            promised_delivery_at=promised_delivery_at,
            delivered_at=delivered_at,
            now=now,
            order_created_at=order_created_at,
            delivery_record_present=True,
            delivery_status=normalized_status,
            delivery_created_at=delivery_created_at,
            assigned_at=assigned_at,
            dispatched_at=dispatched_at,
        )
        sla_status = sla["sla_status"]
        sla_counts[sla_status] += 1
        if (
            normalized_status == "DELIVERED"
            and delivery_status_matches_completion(
                normalized_status,
                delivered_at,
            )
        ):
            completed_deliveries += 1
            if sla_status in {"ON_TIME", "BREACHED"}:
                sla_evaluable_completed_deliveries += 1
                if sla_status == "ON_TIME":
                    on_time_completed_deliveries += 1
                else:
                    late_completed_deliveries += 1

    on_time_rate = (
        round(
            on_time_completed_deliveries
            / sla_evaluable_completed_deliveries
            * 100,
            1,
        )
        if sla_evaluable_completed_deliveries
        else None
    )

    return {
        "total_orders": total_orders,
        "pending_orders": pending_orders,
        "active_deliveries": active_deliveries,
        "open_exceptions": open_exceptions,
        "available_delivery_partners": available_partners,
        "inventory_records": inventory_records,
        "total_deliveries": total_deliveries,
        "total_delivery_partners": total_delivery_partners,
        "available_inventory_units": int(available_inventory_units),
        "reserved_inventory_units": int(reserved_inventory_units),
        "zero_available_inventory_records": zero_available_inventory_records,
        "sla_performance": {
            "on_time_rate": on_time_rate,
            "completed_deliveries": completed_deliveries,
            "sla_evaluable_completed_deliveries": (
                sla_evaluable_completed_deliveries
            ),
            "unclassified_completed_deliveries": (
                completed_deliveries - sla_evaluable_completed_deliveries
            ),
            "on_time_completed_deliveries": on_time_completed_deliveries,
            "late_completed_deliveries": late_completed_deliveries,
            "at_risk_deliveries": sla_counts["AT_RISK"],
            "breached_deliveries": sla_counts["BREACHED"],
            "unclassified_deliveries": sla_counts["UNKNOWN"],
        },
    }
