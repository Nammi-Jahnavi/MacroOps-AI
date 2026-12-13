
from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models.order import Order
from app.models.delivery import Delivery
from app.services.delivery_integrity import ORDER_STATUSES, normalize_status
from app.services.sla_service import calculate_validated_sla_status
from app.services.sla_risk_service import (
    SlaRiskModelArtifactError,
    predict_sla_risk,
)
from app.schemas.sla_risk import SlaRiskPredictionResponse
from fastapi import HTTPException

router = APIRouter(prefix="/api/sla", tags=["SLA Monitoring"])


@router.get("/orders")
def get_orders_sla(db: Session = Depends(get_db)):

    query = (
        select(Order, Delivery)
        .outerjoin(Delivery, Delivery.order_id == Order.id)
        .order_by(Order.promised_delivery_at.asc())
    )

    results = db.execute(query).all()

    orders = []
    now = datetime.now(timezone.utc)

    for order, delivery in results:
        delivered_at = delivery.delivered_at if delivery is not None else None
        delivery_status = (
            delivery.delivery_status if delivery is not None else None
        )

        sla = calculate_validated_sla_status(
            promised_delivery_at=order.promised_delivery_at,
            delivered_at=delivered_at,
            now=now,
            order_created_at=order.created_at,
            delivery_record_present=delivery is not None,
            delivery_status=delivery_status,
            delivery_created_at=(
                delivery.created_at if delivery is not None else None
            ),
            assigned_at=delivery.assigned_at if delivery is not None else None,
            dispatched_at=(
                delivery.dispatched_at if delivery is not None else None
            ),
        )

        orders.append({
            "delivery_id": (
                str(delivery.id) if delivery is not None else None
            ),
            "order_id": str(order.id),
            "order_number": order.order_number,
            "order_status": normalize_status(
                order.order_status,
                ORDER_STATUSES,
            ),
            "promised_delivery_at": order.promised_delivery_at,
            "delivered_at": delivered_at,
            "sla_status": sla["sla_status"],
            "minutes_remaining": sla["minutes_remaining"],
            "minutes_overdue": sla["minutes_overdue"],
        })

    return {
        "total_orders": len(orders),
        "orders": orders,
    }


@router.get(
    "/risk-predictions",
    response_model=SlaRiskPredictionResponse,
)
def get_sla_risk_predictions(db: Session = Depends(get_db)):
    try:
        return predict_sla_risk(db)
    except SlaRiskModelArtifactError as error:
        raise HTTPException(
            status_code=503,
            detail="SLA risk model is unavailable.",
        ) from error
