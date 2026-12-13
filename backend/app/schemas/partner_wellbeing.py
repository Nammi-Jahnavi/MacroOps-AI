import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from app.models.partner_wellbeing import WellbeingMood


class WellbeingCheckInCreate(BaseModel):
    partner_id: uuid.UUID
    mood: WellbeingMood
    stress_level: int = Field(ge=1, le=5)
    personal_note: str | None = Field(default=None, max_length=3000)


class WellbeingCheckInResponse(BaseModel):
    check_in_id: str
    partner_id: str
    mood: WellbeingMood
    stress_level: int
    ai_guidance: str
    submitted_at: datetime
