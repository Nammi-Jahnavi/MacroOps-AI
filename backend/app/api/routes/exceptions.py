
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from uuid import UUID

from app.api.write_access import require_write_access
from app.db.session import get_db
from app.models.order import Order
from app.models.delivery import Delivery
from app.models.exception import ExceptionRecord
from sqlalchemy import select

router = APIRouter(
    prefix="/api/exceptions",
    tags=["Exception Management"],
)


@router.post("/", dependencies=[Depends(require_write_access)])
def create_exception(
    order_id: UUID,
    exception_type: str,
    description: str,
    severity: str = "MEDIUM",
    delivery_id: UUID | None = None,
    db: Session = Depends(get_db),
):
    # Check whether the order exists
    order = db.get(Order, order_id)

    if order is None:
        raise HTTPException(
            status_code=404,
            detail="Order not found",
        )

    # Check whether the delivery exists and belongs to this order
    if delivery_id is not None:
        delivery = db.get(Delivery, delivery_id)

        if delivery is None or delivery.order_id != order.id:
            raise HTTPException(
                status_code=404,
                detail="Delivery not found for this order",
            )

    # Validate severity
    severity = severity.upper()

    if severity not in ["LOW", "MEDIUM", "HIGH", "CRITICAL"]:
        raise HTTPException(
            status_code=400,
            detail="Invalid severity level",
        )

    # Create the exception record
    exception = ExceptionRecord(
        order_id=order.id,
        delivery_id=delivery_id,
        exception_type=exception_type.upper(),
        severity=severity,
        description=description,
        exception_status="OPEN",
        detected_at=datetime.now(timezone.utc),
    )

    db.add(exception)
    db.commit()
    db.refresh(exception)

    return {
        "message": "Exception created successfully",
        "exception_id": str(exception.id),
        "order_id": str(exception.order_id),
        "exception_type": exception.exception_type,
        "severity": exception.severity,
        "exception_status": exception.exception_status,
        "detected_at": exception.detected_at,
    }
@router.get("/")
def get_all_exceptions(db: Session = Depends(get_db)):

    query = (
        select(ExceptionRecord)
        .order_by(ExceptionRecord.detected_at.desc())
    )

    exceptions = db.scalars(query).all()

    return {
        "total_exceptions": len(exceptions),
        "exceptions": [
            {
                "exception_id": str(item.id),
                "order_id": str(item.order_id),
                "delivery_id": str(item.delivery_id) if item.delivery_id else None,
                "exception_type": item.exception_type,
                "severity": item.severity,
                "description": item.description,
                "exception_status": item.exception_status,
                "detected_at": item.detected_at,
                "resolved_at": item.resolved_at,
            }
            for item in exceptions
        ],
    }
@router.patch(
    "/{exception_id}/status",
    dependencies=[Depends(require_write_access)],
)
def update_exception_status(
    exception_id: UUID,
    status: str,
    db: Session = Depends(get_db),
):
    exception = db.get(ExceptionRecord, exception_id)

    if exception is None:
        raise HTTPException(
            status_code=404,
            detail="Exception not found",
        )

    status = status.upper()

    if status not in ["OPEN", "IN_PROGRESS", "RESOLVED"]:
        raise HTTPException(
            status_code=400,
            detail="Invalid exception status",
        )

    exception.exception_status = status

    if status == "RESOLVED":
        exception.resolved_at = datetime.now(timezone.utc)
    else:
        exception.resolved_at = None

    db.commit()
    db.refresh(exception)

    return {
        "message": "Exception status updated successfully",
        "exception_id": str(exception.id),
        "exception_status": exception.exception_status,
        "resolved_at": exception.resolved_at,
    }