
import uuid
from datetime import datetime, timezone

from sqlalchemy import DateTime, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class DeliveryPartner(Base):
    __tablename__ = "delivery_partners"

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True, default=uuid.uuid4
    )

    partner_code: Mapped[str] = mapped_column(
        String(50), unique=True, nullable=False, index=True
    )

    display_name: Mapped[str] = mapped_column(
        String(100), nullable=False
    )

    availability_status: Mapped[str] = mapped_column(
        String(30), default="AVAILABLE", nullable=False
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False
    )
