from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field


class SlaRiskPrediction(BaseModel):
    order_id: UUID
    order_number: str
    predicted_breach: bool
    breach_probability: float = Field(ge=0.0, le=1.0)
    prediction_timestamp: datetime


class SlaRiskPredictionResponse(BaseModel):
    model_identifier: str
    prediction_point: str
    threshold: float
    total_orders_examined: int
    scored: int
    skipped: int
    skipped_reason_counts: dict[str, int]
    predictions: list[SlaRiskPrediction]
    experimental_notice: str
