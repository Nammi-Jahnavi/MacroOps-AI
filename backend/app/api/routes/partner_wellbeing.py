from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models.partner_wellbeing import WellbeingResource


router = APIRouter(
    prefix="/api/wellbeing",
    tags=["Partner Learning & Wellbeing"],
)


@router.get("/resources/")
def get_wellbeing_resources(db: Session = Depends(get_db)):
    resources = db.scalars(
        select(WellbeingResource)
        .where(WellbeingResource.is_active.is_(True))
        .order_by(WellbeingResource.created_at.desc())
    ).all()

    return {
        "total_resources": len(resources),
        "resources": [
            {
                "resource_id": str(resource.id),
                "title": resource.title,
                "description": resource.description,
                "category": resource.category,
                "content": resource.content,
                "estimated_reading_time": resource.estimated_reading_time,
                "is_active": resource.is_active,
                "created_at": resource.created_at,
            }
            for resource in resources
        ],
    }


@router.get("/resources/{resource_id}")
def get_wellbeing_resource(resource_id: UUID, db: Session = Depends(get_db)):
    resource = db.get(WellbeingResource, resource_id)

    if resource is None or not resource.is_active:
        raise HTTPException(
            status_code=404,
            detail="Wellbeing resource not found.",
        )

    return {
        "resource_id": str(resource.id),
        "title": resource.title,
        "description": resource.description,
        "category": resource.category,
        "content": resource.content,
        "estimated_reading_time": resource.estimated_reading_time,
        "is_active": resource.is_active,
        "created_at": resource.created_at,
    }
