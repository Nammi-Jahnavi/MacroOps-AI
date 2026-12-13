
import uuid
from datetime import datetime, timezone

from sqlalchemy import DateTime, ForeignKey, JSON, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class PartnerLearningProfile(Base):
    __tablename__ = "partner_learning_profiles"

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True,
        default=uuid.uuid4,
    )

    partner_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("delivery_partners.id"),
        unique=True,
        nullable=False,
        index=True,
    )

    learning_interests: Mapped[list] = mapped_column(
        JSON,
        default=list,
        nullable=False,
    )

    experience_level: Mapped[str] = mapped_column(
        String(30),
        default="BEGINNER",
        nullable=False,
    )

    preferred_learning_style: Mapped[str] = mapped_column(
        String(50),
        default="READING",
        nullable=False,
    )

    learning_goals: Mapped[list] = mapped_column(
        JSON,
        default=list,
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
