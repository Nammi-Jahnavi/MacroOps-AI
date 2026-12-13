
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.api.write_access import require_write_access
from app.models.learning_resource import LearningResource


router = APIRouter(
    prefix="/api/learning-resources",
    tags=["Partner Learning & Wellbeing"],
)


# Request schema for creating a learning resource
class LearningResourceCreate(BaseModel):
    title: str = Field(min_length=1, max_length=150)
    description: str = Field(min_length=1)
    category: str = Field(min_length=1, max_length=50)
    learning_content: str = Field(min_length=1)
    difficulty_level: str = "BEGINNER"
    estimated_duration_minutes: int | None = Field(
        default=None,
        gt=0,
    )

    @field_validator("title", "description", "learning_content")
    @classmethod
    def validate_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("This field cannot be empty.")
        return value

    @field_validator("category", "difficulty_level")
    @classmethod
    def normalize_values(cls, value: str) -> str:
        value = value.strip().upper()
        if not value:
            raise ValueError("This field cannot be empty.")
        return value

    @field_validator("difficulty_level")
    @classmethod
    def validate_difficulty(cls, value: str) -> str:
        if value not in ["BEGINNER", "INTERMEDIATE", "ADVANCED"]:
            raise ValueError("Invalid difficulty level.")
        return value


# Request schema for updating a learning resource
class LearningResourceUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=150)
    description: str | None = Field(default=None, min_length=1)
    category: str | None = Field(default=None, min_length=1, max_length=50)
    learning_content: str | None = Field(default=None, min_length=1)
    difficulty_level: str | None = None
    estimated_duration_minutes: int | None = Field(default=None, gt=0)
    is_active: bool | None = None

    @field_validator("title", "description", "learning_content")
    @classmethod
    def validate_text(cls, value: str | None) -> str | None:
        if value is None:
            return value
        value = value.strip()
        if not value:
            raise ValueError("This field cannot be empty.")
        return value

    @field_validator("category", "difficulty_level")
    @classmethod
    def normalize_values(cls, value: str | None) -> str | None:
        if value is None:
            return value
        value = value.strip().upper()
        if not value:
            raise ValueError("This field cannot be empty.")
        return value

    @field_validator("difficulty_level")
    @classmethod
    def validate_difficulty(cls, value: str | None) -> str | None:
        if value is not None and value not in [
            "BEGINNER",
            "INTERMEDIATE",
            "ADVANCED",
        ]:
            raise ValueError("Invalid difficulty level.")
        return value


# Common response format
def resource_response(resource: LearningResource) -> dict:
    return {
        "resource_id": str(resource.id),
        "title": resource.title,
        "description": resource.description,
        "category": resource.category,
        "learning_content": resource.learning_content,
        "difficulty_level": resource.difficulty_level,
        "estimated_duration_minutes": resource.estimated_duration_minutes,
        "is_active": resource.is_active,
        "created_at": resource.created_at,
    }


# Create a learning resource
@router.post("/", dependencies=[Depends(require_write_access)])
def create_learning_resource(
    request: LearningResourceCreate,
    db: Session = Depends(get_db),
):
    resource = LearningResource(
        **request.model_dump(),
    )

    db.add(resource)
    db.commit()
    db.refresh(resource)

    return {
        "message": "Learning resource created successfully.",
        "resource": resource_response(resource),
    }


# Get all learning resources
@router.get("/")
def get_learning_resources(
    include_inactive: bool = False,
    db: Session = Depends(get_db),
):
    query = select(LearningResource).order_by(
        LearningResource.created_at.desc()
    )

    if not include_inactive:
        query = query.where(LearningResource.is_active.is_(True))

    resources = db.scalars(query).all()

    return {
        "total_resources": len(resources),
        "resources": [
            resource_response(item)
            for item in resources
        ],
    }


# Get one learning resource
@router.get("/{resource_id}")
def get_learning_resource(
    resource_id: UUID,
    db: Session = Depends(get_db),
):
    resource = db.get(LearningResource, resource_id)

    if resource is None:
        raise HTTPException(
            status_code=404,
            detail="Learning resource not found.",
        )

    return resource_response(resource)


# Update a learning resource
@router.patch("/{resource_id}", dependencies=[Depends(require_write_access)])
def update_learning_resource(
    resource_id: UUID,
    request: LearningResourceUpdate,
    db: Session = Depends(get_db),
):
    resource = db.get(LearningResource, resource_id)

    if resource is None:
        raise HTTPException(
            status_code=404,
            detail="Learning resource not found.",
        )

    updates = request.model_dump(exclude_unset=True)

    for field, value in updates.items():
        setattr(resource, field, value)

    db.commit()
    db.refresh(resource)

    return {
        "message": "Learning resource updated successfully.",
        "resource": resource_response(resource),
    }


# Deactivate a learning resource instead of deleting it
@router.delete(
    "/{resource_id}",
    dependencies=[Depends(require_write_access)],
)
def deactivate_learning_resource(
    resource_id: UUID,
    db: Session = Depends(get_db),
):
    resource = db.get(LearningResource, resource_id)

    if resource is None:
        raise HTTPException(
            status_code=404,
            detail="Learning resource not found.",
        )

    resource.is_active = False

    db.commit()
    db.refresh(resource)

    return {
        "message": "Learning resource deactivated successfully.",
        "resource_id": str(resource.id),
        "is_active": resource.is_active,
    }
