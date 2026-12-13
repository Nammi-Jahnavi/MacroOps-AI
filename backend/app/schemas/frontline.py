from pydantic import BaseModel, Field
from uuid import UUID
from typing import Literal


class FrontlineQuestionRequest(BaseModel):
    question: str = Field(min_length=1, max_length=1500)
    language: Literal["en", "hi", "te"] = "en"
    order_id: UUID | None = None
    order_number: str | None = Field(default=None, max_length=50)
    exception_id: UUID | None = None


class FrontlineQuestionResponse(BaseModel):
    question: str
    language: str
    answer: str
    recorded_facts: list[str]
    what_needs_attention: list[str]
    missing_information: list[str]
    suggested_next_steps: list[str]
    sop_guidance_available: bool
    sop_guidance: str | None = None
