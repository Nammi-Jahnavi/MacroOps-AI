
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.api.write_access import require_write_access
from app.models.delivery_partner import DeliveryPartner
from app.models.partner_learning_profile import PartnerLearningProfile


router = APIRouter(
    prefix="/api/partner-learning-profiles",
    tags=["Partner Learning & Wellbeing"],
)


# Create profile request
class LearningProfileCreate(BaseModel):
    learning_interests: list[str] = Field(default_factory=list)
    experience_level: str = "BEGINNER"
    preferred_learning_style: str = "READING"
    learning_goals: list[str] = Field(default_factory=list)

    @field_validator("learning_interests", "learning_goals")
    @classmethod
    def validate_lists(cls, values: list[str]) -> list[str]:
        cleaned = [value.strip().upper() for value in values]

        if any(not value for value in cleaned):
            raise ValueError("Learning interests and goals cannot be empty.")

        return list(dict.fromkeys(cleaned))

    @field_validator("experience_level")
    @classmethod
    def validate_experience(cls, value: str) -> str:
        value = value.strip().upper()

        if value not in ["BEGINNER", "INTERMEDIATE", "ADVANCED"]:
            raise ValueError("Invalid experience level.")

        return value

    @field_validator("preferred_learning_style")
    @classmethod
    def validate_learning_style(cls, value: str) -> str:
        value = value.strip().upper()

        if value not in ["READING", "VIDEO", "INTERACTIVE"]:
            raise ValueError("Invalid learning style.")

        return value


# Update profile request
class LearningProfileUpdate(BaseModel):
    learning_interests: list[str] | None = None
    experience_level: str | None = None
    preferred_learning_style: str | None = None
    learning_goals: list[str] | None = None

    @field_validator("learning_interests", "learning_goals")
    @classmethod
    def validate_lists(cls, values: list[str] | None) -> list[str] | None:
        if values is None:
            return values

        cleaned = [value.strip().upper() for value in values]

        if any(not value for value in cleaned):
            raise ValueError("Learning interests and goals cannot be empty.")

        return list(dict.fromkeys(cleaned))

    @field_validator("experience_level")
    @classmethod
    def validate_experience(cls, value: str | None) -> str | None:
        if value is None:
            return value

        value = value.strip().upper()

        if value not in ["BEGINNER", "INTERMEDIATE", "ADVANCED"]:
            raise ValueError("Invalid experience level.")

        return value

    @field_validator("preferred_learning_style")
    @classmethod
    def validate_learning_style(cls, value: str | None) -> str | None:
        if value is None:
            return value

        value = value.strip().upper()

        if value not in ["READING", "VIDEO", "INTERACTIVE"]:
            raise ValueError("Invalid learning style.")

        return value


# Common response format
def profile_response(profile: PartnerLearningProfile) -> dict:
    return {
        "profile_id": str(profile.id),
        "partner_id": str(profile.partner_id),
        "learning_interests": profile.learning_interests,
        "experience_level": profile.experience_level,
        "preferred_learning_style": profile.preferred_learning_style,
        "learning_goals": profile.learning_goals,
        "created_at": profile.created_at,
        "updated_at": profile.updated_at,
    }


# Create a partner learning profile
@router.post("/", dependencies=[Depends(require_write_access)])
def create_learning_profile(
    partner_id: UUID,
    request: LearningProfileCreate,
    db: Session = Depends(get_db),
):
    partner = db.get(DeliveryPartner, partner_id)

    if partner is None:
        raise HTTPException(
            status_code=404,
            detail="Delivery partner not found.",
        )

    existing_profile = db.query(PartnerLearningProfile).filter(
        PartnerLearningProfile.partner_id == partner_id
    ).first()

    if existing_profile is not None:
        raise HTTPException(
            status_code=409,
            detail="Learning profile already exists for this partner.",
        )

    profile = PartnerLearningProfile(
        partner_id=partner_id,
        **request.model_dump(),
    )

    db.add(profile)
    db.commit()
    db.refresh(profile)

    return {
        "message": "Partner learning profile created successfully.",
        "profile": profile_response(profile),
    }


# Retrieve a partner learning profile
@router.get("/{partner_id}")
def get_learning_profile(
    partner_id: UUID,
    db: Session = Depends(get_db),
):
    profile = db.query(PartnerLearningProfile).filter(
        PartnerLearningProfile.partner_id == partner_id
    ).first()

    if profile is None:
        raise HTTPException(
            status_code=404,
            detail="Learning profile not found.",
        )

    return profile_response(profile)


# Update a partner learning profile
@router.patch(
    "/{partner_id}",
    dependencies=[Depends(require_write_access)],
)
def update_learning_profile(
    partner_id: UUID,
    request: LearningProfileUpdate,
    db: Session = Depends(get_db),
):
    profile = db.query(PartnerLearningProfile).filter(
        PartnerLearningProfile.partner_id == partner_id
    ).first()

    if profile is None:
        raise HTTPException(
            status_code=404,
            detail="Learning profile not found.",
        )

    updates = request.model_dump(exclude_unset=True)

    for field, value in updates.items():
        setattr(profile, field, value)

    db.commit()
    db.refresh(profile)

    return {
        "message": "Partner learning profile updated successfully.",
        "profile": profile_response(profile),
    }
