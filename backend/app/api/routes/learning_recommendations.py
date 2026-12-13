
import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.services.learning_recommendation_service import (
    get_personalized_recommendations,
)

router = APIRouter(
    prefix="/api/learning-recommendations",
    tags=["Learning Recommendations"],
)


@router.get("/{partner_id}")
def get_recommendations(
    partner_id: uuid.UUID,
    db: Session = Depends(get_db),
):
    result = get_personalized_recommendations(
        partner_id=partner_id,
        db=db,
    )

    if "error" in result:
        raise HTTPException(
            status_code=404,
            detail=result["error"],
        )

    return result
