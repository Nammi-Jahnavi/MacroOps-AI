import json
from datetime import datetime
from enum import Enum
from typing import Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    field_validator,
    model_validator,
)


Language = Literal["en", "hi", "te"]


class ToolId(str, Enum):
    OPERATIONS_OVERVIEW = "operations.overview"
    SLA_ORDERS = "sla.orders"
    SLA_RISK_PREDICTIONS = "sla.risk_predictions"
    EXCEPTIONS_FOR_SCOPE = "exceptions.for_scope"
    DELIVERY_OVERVIEW = "delivery.overview"
    RAG_DELIVERY_RECORDS = "rag.delivery_records"
    RAG_PARTNER_RECORDS = "rag.partner_records"


class PredictionMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model_identifier: str = Field(min_length=1, max_length=100)
    model_version: str = Field(min_length=1, max_length=100)
    prediction_point: str = Field(min_length=1, max_length=100)
    threshold: float = Field(ge=0.0, le=1.0)
    is_experimental: bool
    notice: str = Field(min_length=1, max_length=500)

    @field_validator(
        "model_identifier", "model_version", "prediction_point", "notice"
    )
    @classmethod
    def validate_non_empty_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Value cannot be empty.")
        return value


class OrchestratorRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: UUID
    question: str = Field(min_length=1, max_length=1000)
    language: Language
    order_id: UUID | None = None
    order_number: str | None = Field(default=None, min_length=1, max_length=50)
    exception_id: UUID | None = None

    @field_validator("question")
    @classmethod
    def validate_question(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Question cannot be empty.")
        return value

    @field_validator("order_number")
    @classmethod
    def validate_order_number(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError("Order number cannot be empty.")
        return value


class OrchestrationTask(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    request_id: UUID
    parent_id: UUID | None = None
    intent: Literal[
        "greeting",
        "order_detail",
        "operations_overview",
        "sla_query",
        "exception_query",
        "delivery_query",
        "multi_domain",
        "general",
    ]
    question: str = Field(min_length=1, max_length=1000)
    language: Language
    tool_ids: tuple[ToolId, ...] = Field(max_length=7)
    order_id: UUID | None = None
    order_number: str | None = Field(default=None, min_length=1, max_length=50)
    exception_id: UUID | None = None
    read_only: Literal[True]
    deadline_at: datetime

    @field_validator("question")
    @classmethod
    def validate_question(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Question cannot be empty.")
        return value

    @field_validator("order_number")
    @classmethod
    def validate_order_number(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError("Order number cannot be empty.")
        return value

    @field_validator("tool_ids")
    @classmethod
    def validate_unique_tool_ids(
        cls, value: tuple[ToolId, ...]
    ) -> tuple[ToolId, ...]:
        if len(value) != len(set(value)):
            raise ValueError("Tool IDs must be unique.")
        return value

    @field_validator("deadline_at")
    @classmethod
    def validate_timezone_aware_deadline(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Deadline must include a timezone.")
        return value

    @model_validator(mode="after")
    def validate_intent_tool_compatibility(self) -> "OrchestrationTask":
        tool_ids = set(self.tool_ids)
        allowed_tools = {
            "greeting": set(),
            "order_detail": {
                ToolId.SLA_ORDERS,
                ToolId.EXCEPTIONS_FOR_SCOPE,
                ToolId.DELIVERY_OVERVIEW,
                ToolId.RAG_DELIVERY_RECORDS,
                ToolId.RAG_PARTNER_RECORDS,
            },
            "operations_overview": {ToolId.OPERATIONS_OVERVIEW},
            "sla_query": {
                ToolId.SLA_ORDERS,
                ToolId.SLA_RISK_PREDICTIONS,
            },
            "exception_query": {
                ToolId.RAG_DELIVERY_RECORDS,
                ToolId.EXCEPTIONS_FOR_SCOPE,
            },
            "delivery_query": {
                ToolId.DELIVERY_OVERVIEW,
                ToolId.RAG_DELIVERY_RECORDS,
                ToolId.RAG_PARTNER_RECORDS,
            },
            "multi_domain": set(ToolId),
            "general": set(ToolId),
        }[self.intent]

        if not tool_ids.issubset(allowed_tools):
            raise ValueError("Tool IDs are incompatible with the task intent.")

        if self.intent == "greeting" and tool_ids:
            raise ValueError("Greeting tasks cannot include operational tools.")

        required_tools = {
            "order_detail": {ToolId.SLA_ORDERS, ToolId.RAG_DELIVERY_RECORDS},
            "operations_overview": {ToolId.OPERATIONS_OVERVIEW},
            "sla_query": {ToolId.SLA_ORDERS, ToolId.SLA_RISK_PREDICTIONS},
            "exception_query": {
                ToolId.RAG_DELIVERY_RECORDS,
                ToolId.EXCEPTIONS_FOR_SCOPE,
            },
            "delivery_query": {
                ToolId.DELIVERY_OVERVIEW,
                ToolId.RAG_DELIVERY_RECORDS,
                ToolId.RAG_PARTNER_RECORDS,
            },
        }.get(self.intent, set())

        if required_tools and not tool_ids.intersection(required_tools):
            raise ValueError("Task intent requires a compatible tool.")
        if self.intent == "exception_query":
            if not {
                ToolId.RAG_DELIVERY_RECORDS,
                ToolId.EXCEPTIONS_FOR_SCOPE,
            }.issubset(tool_ids):
                raise ValueError(
                    "Exception tasks require scoped order preflight and retrieval."
                )
            if self.order_number is None:
                raise ValueError(
                    "Exception tasks require a validated order number."
                )
        if self.intent != "greeting" and not tool_ids:
            raise ValueError("Non-greeting tasks require at least one tool.")
        if self.intent == "multi_domain" and len(tool_ids) < 2:
            raise ValueError("Multi-domain tasks require at least two tools.")

        return self


class EvidenceFact(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_tool: ToolId
    record_type: str = Field(min_length=1, max_length=100)
    record_id: str | None = Field(default=None, min_length=1, max_length=200)
    field: str = Field(min_length=1, max_length=100)
    value: JsonValue
    kind: Literal["observed", "computed", "predicted"]
    source_service: str = Field(min_length=1, max_length=100)
    retrieved_at: datetime
    derivation: str | None = Field(default=None, max_length=500)
    prediction: PredictionMetadata | None = None

    @field_validator("derivation")
    @classmethod
    def normalize_derivation(cls, value: str | None) -> str | None:
        return value.strip() if value is not None else None

    @field_validator("value")
    @classmethod
    def validate_json_value(cls, value: JsonValue) -> JsonValue:
        try:
            json.dumps(value, allow_nan=False)
        except (TypeError, ValueError) as error:
            raise ValueError("Evidence value must be valid JSON data.") from error
        return value

    @model_validator(mode="after")
    def validate_provenance(self) -> "EvidenceFact":
        if self.kind == "computed" and not self.derivation:
            raise ValueError("Computed evidence requires a derivation.")
        if self.kind == "predicted" and self.prediction is None:
            raise ValueError("Predicted evidence requires prediction metadata.")
        if self.kind != "predicted" and self.prediction is not None:
            raise ValueError(
                "Prediction metadata is only valid for predicted evidence."
            )
        return self


class ToolResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tool_id: ToolId
    status: Literal["ok", "partial", "not_found", "unavailable"]
    data: JsonValue | None = None
    evidence: list[EvidenceFact] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    error_code: str | None = Field(default=None, min_length=1, max_length=100)

    @model_validator(mode="after")
    def unavailable_result_has_no_data(self) -> "ToolResult":
        if self.status == "unavailable" and self.data is not None:
            raise ValueError("Unavailable results cannot contain successful data.")
        return self


class GroundedAnswerResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: UUID
    status: Literal[
        "ok",
        "partial",
        "not_found",
        "unavailable",
        "needs_clarification",
        "unsupported",
    ]
    answer: str = Field(min_length=1)
    evidence: list[EvidenceFact] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    evidence_coverage: Literal["complete", "partial", "insufficient"]
    confidence_basis: list[str] = Field(default_factory=list)
