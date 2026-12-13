from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.services.delivery_management_service import (
    get_delivery_management_overview,
)

router = APIRouter(
    prefix="/api/delivery-management",
    tags=["Delivery Management"],
)


@router.get("/overview")
def delivery_management_overview(
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> dict:
    return get_delivery_management_overview(
        db,
        offset=offset,
        limit=limit,
    )
