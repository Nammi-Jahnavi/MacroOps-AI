
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.order import Order
from app.models.delivery import Delivery
from app.models.exception import ExceptionRecord
from app.models.delivery_partner import DeliveryPartner
from app.models.pick_pack_task import PickPackTask

from app.services.delivery_integrity import (
    ACTIVE_DELIVERY_STATUSES,
    DELIVERY_STATUSES,
    ORDER_STATUSES,
    PARTNER_AVAILABILITY_STATUSES,
    delivery_status_matches_completion,
    normalize_status,
)
from app.services.sla_service import calculate_validated_sla_status


def retrieve_delivery_data(
    db: Session,
    order_number: str | None = None,
) -> list[dict]:

    query = (
        select(
            Order.id,
            Order.order_number,
            Order.order_status,
            Order.created_at.label("order_created_at"),
            Order.promised_delivery_at,
            Delivery.id.label("delivery_id"),
            Delivery.delivery_status,
            Delivery.created_at.label("delivery_created_at"),
            Delivery.assigned_at,
            Delivery.dispatched_at,
            Delivery.delivered_at,
            DeliveryPartner.partner_code,
            DeliveryPartner.display_name,
        )
    )
    if order_number is None:
        query = query.join(Delivery, Delivery.order_id == Order.id)
    else:
        query = (
            query.outerjoin(Delivery, Delivery.order_id == Order.id)
            .where(Order.order_number == order_number)
        )
    query = (
        query.outerjoin(
            DeliveryPartner,
            Delivery.delivery_partner_id == DeliveryPartner.id,
        )
        .order_by(Order.promised_delivery_at.asc())
    )

    results = db.execute(query).all()

    delivery_records = []

    # Use one timestamp so every order is evaluated consistently.
    now = datetime.now(timezone.utc)

    for row in results:
        if hasattr(row, "id"):
            order_id = row.id
            order_number = row.order_number
            order_status = row.order_status
            order_created_at = row.order_created_at
            promised_at = row.promised_delivery_at
            delivery_id = row.delivery_id
            delivery_status = row.delivery_status
            delivery_created_at = row.delivery_created_at
            assigned_at = row.assigned_at
            dispatched_at = row.dispatched_at
            delivered_at = row.delivered_at
            partner_code = row.partner_code
            partner_name = row.display_name
        else:
            (
                order_id,
                order_number,
                order_status,
                order_created_at,
                promised_at,
                delivery_id,
                delivery_status,
                delivery_created_at,
                assigned_at,
                dispatched_at,
                delivered_at,
                partner_code,
                partner_name,
            ) = row

        normalized_delivery_status = (
            normalize_status(delivery_status, DELIVERY_STATUSES)
            if delivery_id is not None
            else None
        )
        sla = calculate_validated_sla_status(
            promised_delivery_at=promised_at,
            delivered_at=delivered_at,
            now=now,
            order_created_at=order_created_at,
            delivery_record_present=delivery_id is not None,
            delivery_status=normalized_delivery_status,
            delivery_created_at=delivery_created_at,
            assigned_at=assigned_at,
            dispatched_at=dispatched_at,
        )

        delivery_records.append({
            "order_id": str(order_id) if order_id is not None else None,
            "delivery_id": (
                str(delivery_id) if delivery_id is not None else None
            ),
            "order_number": order_number,
            "order_status": normalize_status(order_status, ORDER_STATUSES),
            "delivery_status": normalized_delivery_status,
            "promised_delivery_at": (
                promised_at.isoformat()
                if promised_at else None
            ),
            "delivered_at": (
                delivered_at.isoformat()
                if delivered_at else None
            ),
            "sla_status": sla["sla_status"],
            "minutes_remaining": sla["minutes_remaining"],
            "minutes_overdue": sla["minutes_overdue"],
            "partner_code": partner_code,
            "partner_name": partner_name,
        })

    return delivery_records


def retrieve_pick_pack_task_data(
    db: Session,
    order_id: UUID,
) -> list[dict]:
    tasks = db.execute(
        select(PickPackTask)
        .where(PickPackTask.order_id == order_id)
        .order_by(PickPackTask.created_at.asc())
    ).scalars().all()

    return [
        {
            "task_id": str(task.id) if task.id is not None else None,
            "task_type": task.task_type,
            "task_status": task.task_status,
            "started_at": task.started_at.isoformat() if task.started_at else None,
            "completed_at": (
                task.completed_at.isoformat() if task.completed_at else None
            ),
        }
        for task in tasks
    ]


def retrieve_exception_data(
    db: Session,
    order_number: str | None = None,
) -> list[dict]:

    query = (
        select(ExceptionRecord, Order)
        .join(Order, ExceptionRecord.order_id == Order.id)
        .order_by(ExceptionRecord.detected_at.desc())
    )
    if order_number is not None:
        query = query.where(Order.order_number == order_number)

    results = db.execute(query).all()

    exception_records = []

    for exception, order in results:

        exception_records.append({
            "exception_id": str(exception.id) if exception.id is not None else None,
            "order_id": str(order.id) if order.id is not None else None,
            "order_number": order.order_number,
            "exception_type": exception.exception_type,
            "severity": exception.severity,
            "description": exception.description,
            "exception_status": exception.exception_status,
            "detected_at": (
                exception.detected_at.isoformat()
                if exception.detected_at else None
            ),
            "resolved_at": (
                exception.resolved_at.isoformat()
                if exception.resolved_at else None
            ),
        })

    return exception_records


def retrieve_delivery_partner_data(db: Session) -> list[dict]:

    partners = db.execute(
        select(DeliveryPartner).order_by(
            DeliveryPartner.display_name.asc()
        )
    ).scalars().all()

    delivery_rows = db.execute(
        select(
            Delivery.delivery_partner_id,
            Delivery.delivery_status,
            Delivery.delivered_at,
        )
    ).all()

    counts_by_partner: dict[object, dict[str, int]] = {}
    for partner_id, delivery_status, delivered_at in delivery_rows:
        if partner_id is None:
            continue
        counts = counts_by_partner.setdefault(
            partner_id,
            {"total": 0, "active": 0, "completed": 0},
        )
        counts["total"] += 1
        status = normalize_status(delivery_status, DELIVERY_STATUSES)
        consistent_completion = delivery_status_matches_completion(
            status,
            delivered_at,
        )
        if status in ACTIVE_DELIVERY_STATUSES and consistent_completion:
            counts["active"] += 1
        if status == "DELIVERED" and consistent_completion:
            counts["completed"] += 1

    partner_records = []

    for partner in partners:
        counts = counts_by_partner.get(
            partner.id,
            {"total": 0, "active": 0, "completed": 0},
        )

        partner_records.append({
            "partner_code": partner.partner_code,
            "partner_name": partner.display_name,
            "availability_status": normalize_status(
                partner.availability_status,
                PARTNER_AVAILABILITY_STATUSES,
            ),
            "total_deliveries": counts["total"],
            "active_deliveries": counts["active"],
            "completed_deliveries": counts["completed"],
        })

    return partner_records


def retrieve_partner_performance_data(db: Session) -> list[dict]:

    query = (
        select(DeliveryPartner, Delivery, Order)
        .outerjoin(
            Delivery,
            Delivery.delivery_partner_id == DeliveryPartner.id,
        )
        .outerjoin(
            Order,
            Delivery.order_id == Order.id,
        )
        .order_by(DeliveryPartner.display_name.asc())
    )

    results = db.execute(query).all()

    performance = {}

    # Use one timestamp for all partner SLA calculations.
    now = datetime.now(timezone.utc)

    for partner, delivery, order in results:

        if partner.id not in performance:
            performance[partner.id] = {
                "partner_code": partner.partner_code,
                "partner_name": partner.display_name,
                "availability_status": normalize_status(
                    partner.availability_status,
                    PARTNER_AVAILABILITY_STATUSES,
                ),
                "total_deliveries": 0,
                "active_deliveries": 0,
                "completed_deliveries": 0,
                "breached_sla_deliveries": 0,
                "at_risk_deliveries": 0,
                "on_time_completed_deliveries": 0,
                "sla_evaluable_completed_deliveries": 0,
                "breached_order_numbers": [],
                "at_risk_order_numbers": [],
            }

        if delivery is None:
            continue

        record = performance[partner.id]
        record["total_deliveries"] += 1

        status = normalize_status(
            delivery.delivery_status,
            DELIVERY_STATUSES,
        )
        consistent_completion = delivery_status_matches_completion(
            status,
            delivery.delivered_at,
        )

        if status in ACTIVE_DELIVERY_STATUSES and consistent_completion:
            record["active_deliveries"] += 1

        if status == "DELIVERED" and consistent_completion:
            record["completed_deliveries"] += 1

        if order is None:
            continue

        sla = calculate_validated_sla_status(
            promised_delivery_at=order.promised_delivery_at,
            delivered_at=delivery.delivered_at,
            now=now,
            order_created_at=order.created_at,
            delivery_record_present=True,
            delivery_status=status,
            delivery_created_at=delivery.created_at,
            assigned_at=delivery.assigned_at,
            dispatched_at=delivery.dispatched_at,
        )

        if sla["sla_status"] == "BREACHED":
            record["breached_sla_deliveries"] += 1
            record["breached_order_numbers"].append(
                order.order_number
            )

        elif sla["sla_status"] == "AT_RISK":
            record["at_risk_deliveries"] += 1
            record["at_risk_order_numbers"].append(
                order.order_number
            )

        if status == "DELIVERED" and sla["sla_status"] in {"ON_TIME", "BREACHED"}:
            record["sla_evaluable_completed_deliveries"] += 1
            if sla["sla_status"] == "ON_TIME":
                record["on_time_completed_deliveries"] += 1

    for record in performance.values():

        completed = record["sla_evaluable_completed_deliveries"]
        on_time = record["on_time_completed_deliveries"]

        if completed > 0:
            record["on_time_delivery_rate"] = round(
                (on_time / completed) * 100,
                2,
            )
        else:
            record["on_time_delivery_rate"] = None
        del record["sla_evaluable_completed_deliveries"]

    return list(performance.values())
