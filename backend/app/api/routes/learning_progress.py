
from datetime import datetime, timezone
import uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.api.write_access import require_write_access
from app.models.delivery_partner import DeliveryPartner
from app.models.learning_resource import LearningResource
from app.models.partner_learning_progress import PartnerLearningProgress


router = APIRouter(
    prefix="/api/learning-progress",
    tags=["Learning Progress"],
)


class LearningProgressCreate(BaseModel):
    partner_id: uuid.UUID
    resource_id: uuid.UUID


class LearningProgressUpdate(BaseModel):
    status: str | None = None
    progress_percentage: int | None = Field(default=None, ge=0, le=100)

    @field_validator("status")
    @classmethod
    def validate_status(cls, value):
        if value is not None:
            value = value.strip().upper()
            if value not in {"NOT_STARTED", "IN_PROGRESS", "COMPLETED"}:
                raise ValueError("Invalid learning progress status.")
        return value


def progress_response(progress: PartnerLearningProgress) -> dict:
    return {
        "progress_id": str(progress.id),
        "partner_id": str(progress.partner_id),
        "resource_id": str(progress.resource_id),
        "status": progress.status,
        "progress_percentage": progress.progress_percentage,
        "started_at": progress.started_at,
        "completed_at": progress.completed_at,
        "created_at": progress.created_at,
        "updated_at": progress.updated_at,
    }


@router.post("/", dependencies=[Depends(require_write_access)])
def start_learning(
    request: LearningProgressCreate,
    db: Session = Depends(get_db),
):
    partner = db.get(DeliveryPartner, request.partner_id)
    if not partner:
        raise HTTPException(status_code=404, detail="Partner not found.")

    resource = db.get(LearningResource, request.resource_id)
    if not resource or not resource.is_active:
        raise HTTPException(status_code=404, detail="Active learning resource not found.")

    existing = db.scalar(
        select(PartnerLearningProgress).where(
            PartnerLearningProgress.partner_id == request.partner_id,
            PartnerLearningProgress.resource_id == request.resource_id,
        )
    )

    if existing:
        raise HTTPException(
            status_code=409,
            detail="Learning progress already exists for this resource.",
        )

    progress = PartnerLearningProgress(
        partner_id=request.partner_id,
        resource_id=request.resource_id,
        status="IN_PROGRESS",
        progress_percentage=0,
        started_at=datetime.now(timezone.utc),
    )

    db.add(progress)
    db.commit()
    db.refresh(progress)

    return {
        "message": "Learning progress started successfully.",
        "progress": progress_response(progress),
    }


@router.get("/{partner_id}")
def get_learning_progress(
    partner_id: uuid.UUID,
    db: Session = Depends(get_db),
):
    partner = db.get(DeliveryPartner, partner_id)
    if not partner:
        raise HTTPException(status_code=404, detail="Partner not found.")

    progress_records = db.scalars(
        select(PartnerLearningProgress)
        .where(PartnerLearningProgress.partner_id == partner_id)
        .order_by(PartnerLearningProgress.updated_at.desc())
    ).all()

    return {
        "partner_id": str(partner_id),
        "total_resources": len(progress_records),
        "progress": [
            progress_response(record) for record in progress_records
        ],
    }


@router.patch(
    "/{progress_id}",
    dependencies=[Depends(require_write_access)],
)
def update_learning_progress(
    progress_id: uuid.UUID,
    request: LearningProgressUpdate,
    db: Session = Depends(get_db),
):
    progress = db.get(PartnerLearningProgress, progress_id)

    if not progress:
        raise HTTPException(status_code=404, detail="Learning progress not found.")

    updates = request.model_dump(exclude_unset=True)

    if not updates:
        raise HTTPException(status_code=400, detail="No updates provided.")

    new_status = updates.get("status", progress.status)
    new_percentage = updates.get(
        "progress_percentage",
        progress.progress_percentage,
    )

    if new_status == "COMPLETED":
        new_percentage = 100
    elif new_percentage == 100:
        new_status = "COMPLETED"
    elif new_percentage > 0:
        new_status = "IN_PROGRESS"

    if new_status == "NOT_STARTED" and new_percentage != 0:
        raise HTTPException(
            status_code=400,
            detail="NOT_STARTED progress must have 0% completion.",
        )

    now = datetime.now(timezone.utc)

    if new_status == "IN_PROGRESS" and progress.started_at is None:
        progress.started_at = now

    if new_status == "COMPLETED":
        if progress.completed_at is None:
            progress.completed_at = now
    else:
        progress.completed_at = None

    progress.status = new_status
    progress.progress_percentage = new_percentage

    db.commit()
    db.refresh(progress)

    return {
        "message": "Learning progress updated successfully.",
        "progress": progress_response(progress),
    }
