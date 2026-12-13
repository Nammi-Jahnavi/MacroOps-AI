from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.delivery import Delivery
from app.models.delivery_partner import DeliveryPartner
from app.models.order import Order
from app.services.delivery_integrity import (
    ACTIVE_DELIVERY_STATUSES,
    DELIVERY_STATUSES,
    ORDER_STATUSES,
    PARTNER_AVAILABILITY_STATUSES,
    delivery_status_matches_completion,
    normalize_status,
)
from app.services.retrieval_service import (
    retrieve_delivery_partner_data,
)
from app.services.sla_service import calculate_validated_sla_status


def get_delivery_management_overview(
    db: Session,
    offset: int = 0,
    limit: int = 50,
) -> dict:
    partners = retrieve_delivery_partner_data(db)
    now = datetime.now(timezone.utc)
    query = (
        select(
            Delivery.id,
            Delivery.order_id,
            Delivery.delivery_partner_id,
            Delivery.delivery_status,
            Delivery.assigned_at,
            Delivery.dispatched_at,
            Delivery.delivered_at,
            Delivery.created_at.label("delivery_created_at"),
            Order.order_number,
            Order.order_status,
            Order.created_at.label("order_created_at"),
            Order.promised_delivery_at,
            DeliveryPartner.partner_code,
            DeliveryPartner.display_name,
        )
        .join(Order, Delivery.order_id == Order.id)
        .outerjoin(
            DeliveryPartner,
            Delivery.delivery_partner_id == DeliveryPartner.id,
        )
        .order_by(
            Order.promised_delivery_at.asc(),
            Order.order_number.asc(),
            Delivery.created_at.asc(),
            Delivery.id.asc(),
        )
    )

    deliveries = []
    for row in db.execute(query).all():
        delivery_status = normalize_status(
            row.delivery_status,
            DELIVERY_STATUSES,
        )
        order_status = normalize_status(
            row.order_status,
            ORDER_STATUSES,
        )
        sla = calculate_validated_sla_status(
            promised_delivery_at=row.promised_delivery_at,
            delivered_at=row.delivered_at,
            now=now,
            order_created_at=row.order_created_at,
            delivery_record_present=True,
            delivery_status=delivery_status,
            delivery_created_at=row.delivery_created_at,
            assigned_at=row.assigned_at,
            dispatched_at=row.dispatched_at,
        )
        deliveries.append({
            "delivery_id": str(row.id),
            "order_id": str(row.order_id),
            "order_number": row.order_number,
            "order_status": order_status,
            "delivery_status": delivery_status,
            "partner_code": row.partner_code,
            "partner_name": row.display_name,
            "partner_assigned": row.delivery_partner_id is not None,
            "_status_consistent": delivery_status_matches_completion(
                delivery_status,
                row.delivered_at,
            ),
            "assigned_at": row.assigned_at.isoformat() if row.assigned_at else None,
            "dispatched_at": (
                row.dispatched_at.isoformat() if row.dispatched_at else None
            ),
            "delivered_at": (
                row.delivered_at.isoformat() if row.delivered_at else None
            ),
            "promised_delivery_at": (
                row.promised_delivery_at.isoformat()
                if row.promised_delivery_at else None
            ),
            "sla_status": sla["sla_status"],
            "minutes_remaining": sla["minutes_remaining"],
            "minutes_overdue": sla["minutes_overdue"],
        })

    # Count and index repeated order records across the complete result set,
    # before pagination, using a stable delivery-record key.
    records_by_order: dict[str, list[dict]] = {}
    for delivery in deliveries:
        records_by_order.setdefault(delivery["order_number"], []).append(delivery)

    for order_records in records_by_order.values():
        record_count = len(order_records)
        for record_index, delivery in enumerate(order_records, start=1):
            delivery["order_delivery_record_count"] = record_count
            delivery["order_delivery_record_index"] = record_index
            delivery["multiple_delivery_records"] = record_count > 1

    active_deliveries = [
        delivery for delivery in deliveries
        if delivery["delivery_status"] in ACTIVE_DELIVERY_STATUSES
        and delivery["_status_consistent"]
    ]
    completed_deliveries = [
        delivery for delivery in deliveries
        if delivery["delivery_status"] == "DELIVERED"
        and delivery["_status_consistent"]
    ]
    breached_deliveries = [
        delivery for delivery in deliveries
        if delivery["sla_status"] == "BREACHED"
    ]
    at_risk_deliveries = [
        delivery for delivery in deliveries
        if delivery["sla_status"] == "AT_RISK"
    ]
    late_completed_deliveries = [
        delivery for delivery in breached_deliveries
        if delivery["delivered_at"] is not None
    ]
    currently_overdue_deliveries = [
        delivery for delivery in breached_deliveries
        if delivery["delivered_at"] is None
    ]
    unassigned_active = [
        delivery for delivery in active_deliveries
        if not delivery["partner_assigned"]
    ]
    assigned_active_deliveries = [
        delivery for delivery in active_deliveries
        if delivery["partner_assigned"]
    ]
    missing_or_unmatched_partner_active_deliveries = [
        delivery for delivery in assigned_active_deliveries
        if delivery["partner_code"] is None or delivery["partner_name"] is None
    ]
    unknown_delivery_status_deliveries = [
        delivery for delivery in deliveries
        if delivery["delivery_status"] == "UNKNOWN"
    ]
    unknown_sla_status_deliveries = [
        delivery for delivery in deliveries
        if delivery["sla_status"] == "UNKNOWN"
    ]
    on_time_completed_deliveries = [
        delivery for delivery in completed_deliveries
        if delivery["sla_status"] == "ON_TIME"
    ]
    for delivery in deliveries:
        delivery.pop("_status_consistent")

    return {
        "generated_at": now.isoformat(),
        "summary": {
            "total_riders": len(partners),
            "available_riders": sum(
                normalize_status(
                    partner["availability_status"],
                    PARTNER_AVAILABILITY_STATUSES,
                ) == "AVAILABLE"
                for partner in partners
            ),
            "total_deliveries": len(deliveries),
            "active_deliveries": len(active_deliveries),
            "completed_deliveries": len(completed_deliveries),
            "on_time_completed_deliveries": len(on_time_completed_deliveries),
            "sla_breached_deliveries": len(breached_deliveries),
            "late_completed_deliveries": len(late_completed_deliveries),
            "currently_overdue_deliveries": len(currently_overdue_deliveries),
            "approaching_deadline_deliveries": len(at_risk_deliveries),
            "unknown_delivery_status_deliveries": len(
                unknown_delivery_status_deliveries
            ),
            "unknown_sla_status_deliveries": len(
                unknown_sla_status_deliveries
            ),
            "unassigned_active_deliveries": len(unassigned_active),
            "assigned_active_deliveries": len(assigned_active_deliveries),
            "missing_or_unmatched_partner_active_deliveries": len(
                missing_or_unmatched_partner_active_deliveries
            ),
        },
        "partners": partners,
        "deliveries": deliveries[offset:offset + limit],
        "pagination": {
            "offset": offset,
            "limit": limit,
            "total_records": len(deliveries),
            "has_more": offset + limit < len(deliveries),
        },
        "operational_insights": [
            {
                "type": "sla_breached",
                "count": len(breached_deliveries),
                "order_numbers": [
                    item["order_number"] for item in breached_deliveries[:5]
                ],
            },
            {
                "type": "approaching_deadline",
                "count": len(at_risk_deliveries),
                "order_numbers": [
                    item["order_number"] for item in at_risk_deliveries[:5]
                ],
            },
            {
                "type": "unassigned_active",
                "count": len(unassigned_active),
                "order_numbers": [
                    item["order_number"] for item in unassigned_active[:5]
                ],
            },
        ],
        "data_limitations": [
            "Rider availability is a stored status only, not real-time availability; live location and capacity are not recorded.",
            "Unknown statuses and status/timestamp contradictions are excluded from active, completed, and SLA-derived counts; total delivery counts remain record counts. Assigned records without a matching partner cannot be attributed to a listed partner. Delay causes and live tracking are unavailable; generated_at is response time, not source-data freshness.",
        ],
    }
