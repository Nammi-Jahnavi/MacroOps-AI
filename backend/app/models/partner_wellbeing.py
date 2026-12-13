import enum
import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class WellbeingMood(str, enum.Enum):
    GOOD = "GOOD"
    OKAY = "OKAY"
    LOW = "LOW"
    OVERWHELMED = "OVERWHELMED"


class WellbeingResource(Base):
    __tablename__ = "wellbeing_resources"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    title: Mapped[str] = mapped_column(String(150), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    estimated_reading_time: Mapped[int] = mapped_column(Integer, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )


class PartnerWellbeingCheckIn(Base):
    __tablename__ = "partner_wellbeing_check_ins"
    __table_args__ = (
        CheckConstraint(
            "stress_level >= 1 AND stress_level <= 5",
            name="ck_partner_wellbeing_stress_level",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    partner_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("delivery_partners.id"),
        nullable=False,
        index=True,
    )
    mood: Mapped[WellbeingMood] = mapped_column(
        Enum(
            WellbeingMood,
            name="wellbeing_mood",
            values_callable=lambda enum_cls: [item.value for item in enum_cls],
        ),
        nullable=False,
    )
    stress_level: Mapped[int] = mapped_column(Integer, nullable=False)
    personal_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    ai_guidance: Mapped[str] = mapped_column(Text, nullable=False)
    submitted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
