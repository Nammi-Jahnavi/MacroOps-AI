import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class CustomerInteractionScenario(Base):
    __tablename__ = "customer_interaction_scenarios"

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True,
        default=uuid.uuid4,
    )

    title: Mapped[str] = mapped_column(
        String(150),
        nullable=False,
    )

    situation: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )

    customer_message: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )

    question: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )

    category: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        index=True,
    )

    reference_guidance: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )

    difficulty_level: Mapped[str] = mapped_column(
        String(20),
        default="BEGINNER",
        nullable=False,
    )

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )


class CustomerInteractionAttempt(Base):
    __tablename__ = "customer_interaction_attempts"

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True,
        default=uuid.uuid4,
    )

    partner_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("delivery_partners.id"),
        nullable=False,
        index=True,
    )

    scenario_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("customer_interaction_scenarios.id"),
        nullable=False,
        index=True,
    )

    partner_response: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )

    ai_feedback: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )

    submitted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )