from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.services.operations_service import get_operations_overview

router = APIRouter(
    prefix="/api/operations",
    tags=["Operations"],
)


@router.get("/overview")
def operations_overview(db: Session = Depends(get_db)) -> dict:
    return get_operations_overview(db)
