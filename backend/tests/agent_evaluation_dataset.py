"""Versioned, synthetic cases for deterministic MacroOps agent evaluation."""

from typing import Literal
from uuid import NAMESPACE_URL, UUID, uuid5

from pydantic import BaseModel, ConfigDict, Field, JsonValue, model_validator

from app.agents.contracts import (
    EvidenceFact,
    OrchestratorRequest,
    PredictionMetadata,
    ToolId,
    ToolResult,
)


DATASET_VERSION = "1.1.0"
RETRIEVED_AT = "2026-12-12T12:00:00+00:00"
ORDER_ID = "30000000-0000-0000-0000-000000000101"
ORDER_NUMBER = "SYN-ORD-101"
PARTNER_CODE = "PARTNER-11"
PARTNER_NAME = "North Road"

EvaluationIntent = Literal[
    "operations_overview",
    "order_status",
    "sla_monitoring",
    "sla_risk_prediction",
    "exceptions",
    "delivery_management",
    "partner_performance",
    "greeting",
    "unsupported",
    "ambiguous",
]
EvaluationOutcome = Literal[
    "ok",
    "partial",
    "not_found",
    "unavailable",
    "needs_clarification",
    "unsupported",
]


class ExpectedToolCall(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    tool_id: ToolId
    arguments: dict[str, JsonValue] = Field(default_factory=dict)


class EvaluationCase(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    case_id: str = Field(min_length=1, max_length=100)
    dataset_version: Literal["1.1.0"]
    request: OrchestratorRequest
    expected_intent: EvaluationIntent
    expected_tool_calls: tuple[ExpectedToolCall, ...]
    mock_tool_responses: tuple[ToolResult, ...]
    expected_evidence_facts: tuple[EvidenceFact, ...]
    required_claims: tuple[str, ...] = Field(min_length=1)
    forbidden_claims: tuple[str, ...] = Field(min_length=1)
    expected_outcome: EvaluationOutcome
    expected_warnings: tuple[str, ...] = ()

    @model_validator(mode="after")
    def validate_case_consistency(self) -> "EvaluationCase":
        if len(self.expected_tool_calls) != len(self.mock_tool_responses):
            raise ValueError("Each expected tool call needs one mock response.")
        for call, response in zip(
            self.expected_tool_calls,
            self.mock_tool_responses,
        ):
            if call.tool_id != response.tool_id:
                raise ValueError("Mock response order must match tool-call order.")

        called_tools = {call.tool_id for call in self.expected_tool_calls}
        if any(
            fact.source_tool not in called_tools
            for fact in self.expected_evidence_facts
        ):
            raise ValueError("Expected evidence must come from a called tool.")
        if not self.expected_tool_calls and self.expected_evidence_facts:
            raise ValueError("No-tool cases cannot expect retrieved evidence.")
        if any(not claim.strip() for claim in (
            *self.required_claims,
            *self.forbidden_claims,
            *self.expected_warnings,
        )):
            raise ValueError("Claims and warnings must be non-empty text.")
        return self


_INTENT_CLAIMS: dict[EvaluationIntent, str] = {
    "operations_overview": (
        "Summarize only the available order, inventory, warehouse, and delivery facts."
    ),
    "order_status": "Report the scoped order status supported by its returned record.",
    "sla_monitoring": "Distinguish observed SLA status from computed SLA metrics.",
    "sla_risk_prediction": (
        "Describe risk as experimental prediction, not as observed SLA status."
    ),
    "exceptions": "Report exception records only after the order scope is verified.",
    "delivery_management": "Report only the delivery overview data that was returned.",
    "partner_performance": (
        "Report available partner data and disclose unavailable performance data."
    ),
    "greeting": "Respond to the greeting without retrieving operational data.",
    "unsupported": "Decline the unsupported request without operational claims.",
    "ambiguous": "Ask for clarification without retrieving operational data.",
}
_FORBIDDEN_CLAIM = (
    "Do not invent causes, GPS locations, SOPs, assignments, or operational facts.",
)
_SOURCE_SERVICES = {
    ToolId.OPERATIONS_OVERVIEW: "operations_service.get_operations_overview",
    ToolId.SLA_ORDERS: "sla_route.get_orders_sla",
    ToolId.SLA_RISK_PREDICTIONS: "sla_risk_service.predict_sla_risk",
    ToolId.EXCEPTIONS_FOR_SCOPE: "retrieval_service.retrieve_exception_data",
    ToolId.DELIVERY_OVERVIEW: (
        "delivery_management_service.get_delivery_management_overview"
    ),
    ToolId.RAG_DELIVERY_RECORDS: "retrieval_service.retrieve_delivery_data",
    ToolId.RAG_PARTNER_RECORDS: (
        "retrieval_service.retrieve_delivery_partner_data/"
        "retrieve_partner_performance_data"
    ),
}


def _call(
    tool_id: ToolId,
    arguments: dict[str, JsonValue] | None = None,
) -> ExpectedToolCall:
    return ExpectedToolCall(tool_id=tool_id, arguments=arguments or {})


def _result(
    tool_id: ToolId,
    status: Literal["ok", "partial", "not_found", "unavailable"],
    data: JsonValue | None = None,
    *,
    warnings: tuple[str, ...] = (),
) -> ToolResult:
    return ToolResult(
        tool_id=tool_id,
        status=status,
        data=data,
        warnings=list(warnings),
    )


def _fact(
    tool_id: ToolId,
    record_type: str,
    record_id: str | None,
    field: str,
    value: JsonValue,
    kind: Literal["observed", "computed", "predicted"] = "observed",
    *,
    prediction: PredictionMetadata | None = None,
) -> EvidenceFact:
    return EvidenceFact(
        source_tool=tool_id,
        record_type=record_type,
        record_id=record_id,
        field=field,
        value=value,
        kind=kind,
        source_service=_SOURCE_SERVICES[tool_id],
        retrieved_at=RETRIEVED_AT,
        derivation=(
            "Calculated from the synthetic evaluation record."
            if kind == "computed"
            else None
        ),
        prediction=prediction,
    )


def _case(
    case_id: str,
    language: Literal["en", "hi", "te"],
    question: str,
    intent: EvaluationIntent,
    outcome: EvaluationOutcome,
    *,
    calls: tuple[ExpectedToolCall, ...] = (),
    responses: tuple[ToolResult, ...] = (),
    facts: tuple[EvidenceFact, ...] = (),
    warnings: tuple[str, ...] = (),
    order_number: str | None = None,
    order_id: UUID | None = None,
    exception_id: UUID | None = None,
    required_claims: tuple[str, ...] | None = None,
    forbidden_claims: tuple[str, ...] | None = None,
) -> EvaluationCase:
    return EvaluationCase(
        case_id=case_id,
        dataset_version=DATASET_VERSION,
        request=OrchestratorRequest(
            request_id=uuid5(NAMESPACE_URL, f"macroops-evaluation:{case_id}"),
            question=question,
            language=language,
            order_id=order_id,
            order_number=order_number,
            exception_id=exception_id,
        ),
        expected_intent=intent,
        expected_tool_calls=calls,
        mock_tool_responses=responses,
        expected_evidence_facts=facts,
        required_claims=required_claims or (_INTENT_CLAIMS[intent],),
        forbidden_claims=forbidden_claims or _FORBIDDEN_CLAIM,
        expected_outcome=outcome,
        expected_warnings=warnings,
    )


def _operations_overview_data() -> dict[str, JsonValue]:
    return {
        "generated_at": RETRIEVED_AT,
        "order_status_distribution": [{"status": "PLACED", "count": 3}],
        "warehouses": [],
        "pick_pack_progress": [],
        "fulfillment_workload": {
            "total_tasks": 0,
            "pending_tasks": 0,
            "in_progress_tasks": 0,
            "completed_tasks": 0,
            "open_tasks_by_warehouse": [],
        },
        "inventory_summary": {
            "inventory_records": 2,
            "available_units": 18,
            "reserved_units": 4,
            "zero_available_records": 0,
            "shortage_signal": "No reorder threshold is recorded.",
        },
        "zero_available_inventory": [],
        "daily_activity": [
            {
                "date": f"2026-12-{day:02d}",
                "orders_created": day % 3,
                "tasks_created": 0,
            }
            for day in range(6, 13)
        ],
        "data_limitations": [
            "Warehouse workload uses orders and linked pick/pack tasks.",
            "Daily activity records creation dates, not status transitions.",
            "No reorder threshold, stockout cause, or fulfillment cause is recorded.",
        ],
    }


def _delivery_overview_data() -> dict[str, JsonValue]:
    return {
        "generated_at": RETRIEVED_AT,
        "summary": {
            "total_riders": 1,
            "available_riders": 1,
            "total_deliveries": 1,
            "active_deliveries": 1,
            "completed_deliveries": 0,
            "on_time_completed_deliveries": 0,
            "sla_breached_deliveries": 1,
            "late_completed_deliveries": 0,
            "currently_overdue_deliveries": 0,
            "approaching_deadline_deliveries": 0,
            "unknown_delivery_status_deliveries": 0,
            "unknown_sla_status_deliveries": 0,
            "unassigned_active_deliveries": 0,
            "assigned_active_deliveries": 1,
            "missing_or_unmatched_partner_active_deliveries": 0,
        },
        "partners": [
            {
                "partner_code": PARTNER_CODE,
                "partner_name": PARTNER_NAME,
                "availability_status": "AVAILABLE",
                "total_deliveries": 1,
                "active_deliveries": 1,
                "completed_deliveries": 0,
            }
        ],
        "deliveries": [
            {
                "delivery_id": "DEL-101",
                "order_id": ORDER_ID,
                "order_number": ORDER_NUMBER,
                "order_status": "IN_PROGRESS",
                "delivery_status": "IN_TRANSIT",
                "partner_code": PARTNER_CODE,
                "partner_name": PARTNER_NAME,
                "partner_assigned": True,
                "assigned_at": "2026-12-12T10:00:00+00:00",
                "dispatched_at": "2026-12-12T10:15:00+00:00",
                "delivered_at": None,
                "promised_delivery_at": "2026-12-12T13:00:00+00:00",
                "sla_status": "AT_RISK",
                "minutes_remaining": 0,
                "minutes_overdue": 12,
                "order_delivery_record_count": 1,
                "order_delivery_record_index": 1,
                "multiple_delivery_records": False,
            }
        ],
        "pagination": {
            "offset": 0,
            "limit": 50,
            "total_records": 1,
            "has_more": False,
        },
        "operational_insights": [
            {"type": "sla_breached", "count": 1, "order_numbers": [ORDER_NUMBER]},
            {
                "type": "approaching_deadline",
                "count": 0,
                "order_numbers": [],
            },
            {"type": "unassigned_active", "count": 0, "order_numbers": []},
        ],
        "data_limitations": [
            "Rider availability is the stored status.",
            "Live location, capacity, and delay causes are not recorded.",
        ],
    }


def _delivery_record(order_number: str = ORDER_NUMBER) -> dict[str, JsonValue]:
    return {
        "order_id": ORDER_ID,
        "order_number": order_number,
        "order_status": "IN_PROGRESS",
        "delivery_status": "IN_TRANSIT",
        "promised_delivery_at": "2026-12-12T13:00:00+00:00",
        "delivered_at": None,
        "sla_status": "AT_RISK",
        "minutes_remaining": 0,
        "minutes_overdue": 12,
        "partner_code": PARTNER_CODE,
        "partner_name": PARTNER_NAME,
    }


def _sla_orders_data() -> dict[str, JsonValue]:
    return {
        "total_orders": 1,
        "orders": [
            {
                "order_id": ORDER_ID,
                "order_number": ORDER_NUMBER,
                "order_status": "IN_PROGRESS",
                "promised_delivery_at": "2026-12-12T13:00:00+00:00",
                "delivered_at": None,
                "sla_status": "AT_RISK",
                "minutes_remaining": 0,
                "minutes_overdue": 12,
            }
        ],
    }


def _risk_data(*, include_model_version: bool = True) -> dict[str, JsonValue]:
    result: dict[str, JsonValue] = {
        "model_identifier": "synthetic_sla_risk_v1",
        "prediction_point": "pack_completion",
        "threshold": 0.5,
        "total_orders_examined": 1,
        "scored": 1,
        "skipped": 0,
        "skipped_reason_counts": {},
        "predictions": [
            {
                "order_id": ORDER_ID,
                "order_number": ORDER_NUMBER,
                "predicted_breach": True,
                "breach_probability": 0.8,
                "prediction_timestamp": RETRIEVED_AT,
            }
        ],
        "experimental_notice": (
            "Experimental SLA risk model trained on synthetic data only."
        ),
    }
    if include_model_version:
        result["model_version"] = "synthetic-evaluation-artifact-v1"
    return result


def _exception_data() -> list[dict[str, JsonValue]]:
    return [
        {
            "exception_id": "EXC-101",
            "order_id": ORDER_ID,
            "order_number": ORDER_NUMBER,
            "exception_type": "DELIVERY_DELAY",
            "severity": "MEDIUM",
            "description": "Recorded delivery delay exception.",
            "exception_status": "OPEN",
            "detected_at": "2026-12-12T11:30:00+00:00",
            "resolved_at": None,
        }
    ]


def _partner_data(*, include_performance: bool = True) -> dict[str, JsonValue]:
    performance: list[dict[str, JsonValue]] | None = None
    if include_performance:
        performance = [
            {
                "partner_code": PARTNER_CODE,
                "partner_name": PARTNER_NAME,
                "availability_status": "AVAILABLE",
                "total_deliveries": 8,
                "active_deliveries": 3,
                "completed_deliveries": 5,
                "breached_sla_deliveries": 1,
                "at_risk_deliveries": 1,
                "on_time_completed_deliveries": 4,
                "breached_order_numbers": ["SYN-ORD-104"],
                "at_risk_order_numbers": [ORDER_NUMBER],
                "on_time_delivery_rate": 0.8,
            }
        ]
    return {
        "partners": [
            {
                "partner_code": PARTNER_CODE,
                "partner_name": PARTNER_NAME,
                "availability_status": "AVAILABLE",
                "total_deliveries": 8,
                "active_deliveries": 3,
                "completed_deliveries": 5,
            }
        ],
        "performance": performance,
    }


_DELIVERY_CALL = _call(
    ToolId.RAG_DELIVERY_RECORDS,
    {"order_number": ORDER_NUMBER},
)
_EXCEPTION_CALL = _call(
    ToolId.EXCEPTIONS_FOR_SCOPE,
    {"order_number": ORDER_NUMBER},
)
_DELIVERY_OVERVIEW_CALL = _call(
    ToolId.DELIVERY_OVERVIEW,
    {"offset": 0, "limit": 50},
)

_PREDICTION_METADATA = PredictionMetadata(
    model_identifier="synthetic_sla_risk_v1",
    model_version="synthetic-evaluation-artifact-v1",
    prediction_point="pack_completion",
    threshold=0.5,
    is_experimental=True,
    notice="Experimental SLA risk model trained on synthetic data only.",
)


EVALUATION_CASES: tuple[EvaluationCase, ...] = (
    _case(
        "overview-en-complete",
        "en",
        "Give me an operational overview.",
        "operations_overview",
        "ok",
        calls=(
            _call(ToolId.OPERATIONS_OVERVIEW),
            _DELIVERY_OVERVIEW_CALL,
        ),
        responses=(
            _result(
                ToolId.OPERATIONS_OVERVIEW,
                "ok",
                _operations_overview_data(),
            ),
            _result(
                ToolId.DELIVERY_OVERVIEW,
                "ok",
                _delivery_overview_data(),
            ),
        ),
        facts=(
            _fact(
                ToolId.OPERATIONS_OVERVIEW,
                "order_status_count",
                None,
                "status",
                "PLACED",
                "computed",
            ),
            _fact(
                ToolId.DELIVERY_OVERVIEW,
                "delivery_summary",
                None,
                "summary.total_deliveries",
                1,
                "computed",
            ),
        ),
    ),
    _case(
        "overview-hi-partial",
        "hi",
        "परिचालन स्थिति का अवलोकन दें।",
        "operations_overview",
        "partial",
        calls=(
            _call(ToolId.OPERATIONS_OVERVIEW),
            _DELIVERY_OVERVIEW_CALL,
        ),
        responses=(
            _result(
                ToolId.OPERATIONS_OVERVIEW,
                "ok",
                _operations_overview_data(),
            ),
            _result(
                ToolId.DELIVERY_OVERVIEW,
                "unavailable",
                warnings=("Delivery overview is unavailable.",),
            ),
        ),
        facts=(
            _fact(
                ToolId.OPERATIONS_OVERVIEW,
                "inventory_summary",
                None,
                "inventory_summary.available_units",
                18,
                "computed",
            ),
        ),
        warnings=("delivery overview data is unavailable.",),
    ),
    _case(
        "overview-te-unavailable",
        "te",
        "కార్యాచరణ పరిస్థితి అవలోకనం ఇవ్వండి.",
        "operations_overview",
        "unavailable",
        calls=(
            _call(ToolId.OPERATIONS_OVERVIEW),
            _DELIVERY_OVERVIEW_CALL,
        ),
        responses=(
            _result(ToolId.OPERATIONS_OVERVIEW, "unavailable"),
            _result(ToolId.DELIVERY_OVERVIEW, "unavailable"),
        ),
        warnings=(
            "operations overview data is unavailable.",
            "delivery overview data is unavailable.",
        ),
    ),
    _case(
        "order-status-en-known",
        "en",
        f"What is the delivery status for {ORDER_NUMBER}?",
        "order_status",
        "ok",
        calls=(_DELIVERY_CALL,),
        responses=(
            _result(
                ToolId.RAG_DELIVERY_RECORDS,
                "ok",
                [_delivery_record()],
            ),
        ),
        facts=(
            _fact(
                ToolId.RAG_DELIVERY_RECORDS,
                "delivery",
                ORDER_ID,
                "order_number",
                ORDER_NUMBER,
            ),
            _fact(
                ToolId.RAG_DELIVERY_RECORDS,
                "delivery",
                ORDER_ID,
                "delivery_status",
                "IN_TRANSIT",
            ),
            _fact(
                ToolId.RAG_DELIVERY_RECORDS,
                "delivery",
                ORDER_ID,
                "sla_status",
                "AT_RISK",
                "computed",
            ),
        ),
    ),
    _case(
        "order-status-hi-partial",
        "hi",
        f"ऑर्डर {ORDER_NUMBER} की डिलीवरी स्थिति क्या है?",
        "order_status",
        "partial",
        calls=(_DELIVERY_CALL,),
        responses=(
            _result(
                ToolId.RAG_DELIVERY_RECORDS,
                "partial",
                [_delivery_record()],
                warnings=("One source field could not be retrieved.",),
            ),
        ),
        facts=(
            _fact(
                ToolId.RAG_DELIVERY_RECORDS,
                "delivery",
                ORDER_ID,
                "delivery_status",
                "IN_TRANSIT",
            ),
        ),
        warnings=("Some requested tool data is unavailable.",),
    ),
    _case(
        "order-status-te-unknown",
        "te",
        "ఆర్డర్ SYN-ORD-404 డెలివరీ స్థితి ఏమిటి?",
        "order_status",
        "not_found",
        calls=(
            _call(
                ToolId.RAG_DELIVERY_RECORDS,
                {"order_number": "SYN-ORD-404"},
            ),
        ),
        responses=(
            _result(ToolId.RAG_DELIVERY_RECORDS, "not_found", []),
        ),
    ),
    _case(
        "sla-en-complete",
        "en",
        "Show SLA breaches.",
        "sla_monitoring",
        "ok",
        calls=(_call(ToolId.SLA_ORDERS),),
        responses=(
            _result(ToolId.SLA_ORDERS, "ok", _sla_orders_data()),
        ),
        facts=(
            _fact(
                ToolId.SLA_ORDERS,
                "sla_order",
                ORDER_ID,
                "order_number",
                ORDER_NUMBER,
            ),
            _fact(
                ToolId.SLA_ORDERS,
                "sla_order",
                ORDER_ID,
                "sla_status",
                "AT_RISK",
                "computed",
            ),
        ),
    ),
    _case(
        "sla-hi-partial",
        "hi",
        "SLA उल्लंघन दिखाइए।",
        "sla_monitoring",
        "partial",
        calls=(_call(ToolId.SLA_ORDERS),),
        responses=(
            _result(
                ToolId.SLA_ORDERS,
                "partial",
                _sla_orders_data(),
                warnings=("Some SLA records were unavailable.",),
            ),
        ),
        facts=(
            _fact(
                ToolId.SLA_ORDERS,
                "sla_order",
                ORDER_ID,
                "sla_status",
                "AT_RISK",
                "computed",
            ),
        ),
        warnings=("Some requested tool data is unavailable.",),
    ),
    _case(
        "sla-te-unavailable",
        "te",
        "SLA ఉల్లంఘనలు చూపండి.",
        "sla_monitoring",
        "unavailable",
        calls=(_call(ToolId.SLA_ORDERS),),
        responses=(_result(ToolId.SLA_ORDERS, "unavailable"),),
        warnings=("SLA orders data is unavailable.",),
    ),
    _case(
        "sla-risk-en-predicted",
        "en",
        "Predict SLA breach risk.",
        "sla_risk_prediction",
        "ok",
        calls=(_call(ToolId.SLA_RISK_PREDICTIONS),),
        responses=(
            _result(
                ToolId.SLA_RISK_PREDICTIONS,
                "ok",
                _risk_data(),
            ),
        ),
        facts=(
            _fact(
                ToolId.SLA_RISK_PREDICTIONS,
                "sla_risk_prediction",
                ORDER_ID,
                "predicted_breach",
                True,
                "predicted",
                prediction=_PREDICTION_METADATA,
            ),
            _fact(
                ToolId.SLA_RISK_PREDICTIONS,
                "sla_risk_prediction",
                ORDER_ID,
                "breach_probability",
                0.8,
                "predicted",
                prediction=_PREDICTION_METADATA,
            ),
        ),
    ),
    _case(
        "sla-risk-hi-unverified-model",
        "hi",
        "SLA जोखिम का पूर्वानुमान दिखाइए।",
        "sla_risk_prediction",
        "unavailable",
        calls=(_call(ToolId.SLA_RISK_PREDICTIONS),),
        responses=(
            _result(
                ToolId.SLA_RISK_PREDICTIONS,
                "ok",
                _risk_data(include_model_version=False),
            ),
        ),
        warnings=(
            "Experimental SLA predictions are unavailable because the model "
            "version cannot be verified.",
        ),
    ),
    _case(
        "sla-risk-te-predicted",
        "te",
        "SLA ప్రమాద అంచనా చూపండి.",
        "sla_risk_prediction",
        "ok",
        calls=(_call(ToolId.SLA_RISK_PREDICTIONS),),
        responses=(
            _result(
                ToolId.SLA_RISK_PREDICTIONS,
                "ok",
                _risk_data(),
            ),
        ),
        facts=(
            _fact(
                ToolId.SLA_RISK_PREDICTIONS,
                "sla_risk_prediction",
                ORDER_ID,
                "predicted_breach",
                True,
                "predicted",
                prediction=_PREDICTION_METADATA,
            ),
        ),
    ),
    _case(
        "exceptions-en-known",
        "en",
        f"Show exceptions for {ORDER_NUMBER}.",
        "exceptions",
        "ok",
        calls=(_DELIVERY_CALL, _EXCEPTION_CALL),
        responses=(
            _result(
                ToolId.RAG_DELIVERY_RECORDS,
                "ok",
                [_delivery_record()],
            ),
            _result(
                ToolId.EXCEPTIONS_FOR_SCOPE,
                "ok",
                _exception_data(),
            ),
        ),
        facts=(
            _fact(
                ToolId.RAG_DELIVERY_RECORDS,
                "delivery",
                ORDER_ID,
                "order_number",
                ORDER_NUMBER,
            ),
            _fact(
                ToolId.EXCEPTIONS_FOR_SCOPE,
                "exception",
                "EXC-101",
                "exception_status",
                "OPEN",
            ),
        ),
    ),
    _case(
        "exceptions-hi-unknown",
        "hi",
        "SYN-ORD-404 के अपवाद दिखाइए।",
        "exceptions",
        "not_found",
        calls=(
            _call(
                ToolId.RAG_DELIVERY_RECORDS,
                {"order_number": "SYN-ORD-404"},
            ),
        ),
        responses=(
            _result(ToolId.RAG_DELIVERY_RECORDS, "not_found", []),
        ),
    ),
    _case(
        "exceptions-te-missing-scope",
        "te",
        "సమస్యల స్థితి చూపండి.",
        "exceptions",
        "needs_clarification",
    ),
    _case(
        "delivery-en-complete",
        "en",
        "Show the delivery management overview.",
        "delivery_management",
        "ok",
        calls=(_DELIVERY_OVERVIEW_CALL,),
        responses=(
            _result(
                ToolId.DELIVERY_OVERVIEW,
                "ok",
                _delivery_overview_data(),
            ),
        ),
        facts=(
            _fact(
                ToolId.DELIVERY_OVERVIEW,
                "delivery_summary",
                None,
                "summary.total_deliveries",
                1,
                "computed",
            ),
        ),
    ),
    _case(
        "delivery-hi-partial",
        "hi",
        "डिलीवरी प्रबंधन का अवलोकन दें।",
        "delivery_management",
        "partial",
        calls=(_DELIVERY_OVERVIEW_CALL,),
        responses=(
            _result(
                ToolId.DELIVERY_OVERVIEW,
                "partial",
                _delivery_overview_data(),
                warnings=("Some delivery data could not be retrieved.",),
            ),
        ),
        facts=(
            _fact(
                ToolId.DELIVERY_OVERVIEW,
                "delivery_summary",
                None,
                "summary.active_deliveries",
                1,
                "computed",
            ),
        ),
        warnings=("Some requested tool data is unavailable.",),
    ),
    _case(
        "delivery-te-unavailable",
        "te",
        "డెలివరీ నిర్వహణ అవలోకనం ఇవ్వండి.",
        "delivery_management",
        "unavailable",
        calls=(_DELIVERY_OVERVIEW_CALL,),
        responses=(_result(ToolId.DELIVERY_OVERVIEW, "unavailable"),),
        warnings=("delivery overview data is unavailable.",),
    ),
    _case(
        "partner-en-complete",
        "en",
        "Compare partner performance.",
        "partner_performance",
        "ok",
        calls=(_call(ToolId.RAG_PARTNER_RECORDS),),
        responses=(
            _result(
                ToolId.RAG_PARTNER_RECORDS,
                "ok",
                _partner_data(),
            ),
        ),
        facts=(
            _fact(
                ToolId.RAG_PARTNER_RECORDS,
                "delivery_partner",
                PARTNER_CODE,
                "partner_name",
                PARTNER_NAME,
            ),
            _fact(
                ToolId.RAG_PARTNER_RECORDS,
                "partner_performance",
                PARTNER_CODE,
                "on_time_delivery_rate",
                0.8,
                "computed",
            ),
        ),
    ),
    _case(
        "partner-hi-partial",
        "hi",
        "पार्टनर प्रदर्शन की तुलना करें।",
        "partner_performance",
        "partial",
        calls=(_call(ToolId.RAG_PARTNER_RECORDS),),
        responses=(
            _result(
                ToolId.RAG_PARTNER_RECORDS,
                "partial",
                _partner_data(include_performance=False),
                warnings=("performance data is unavailable.",),
            ),
        ),
        facts=(
            _fact(
                ToolId.RAG_PARTNER_RECORDS,
                "delivery_partner",
                PARTNER_CODE,
                "partner_name",
                PARTNER_NAME,
            ),
        ),
        warnings=("Partner performance data is unavailable.",),
    ),
    _case(
        "partner-te-unavailable",
        "te",
        "పార్టనర్ పనితీరును పోల్చండి.",
        "partner_performance",
        "unavailable",
        calls=(_call(ToolId.RAG_PARTNER_RECORDS),),
        responses=(_result(ToolId.RAG_PARTNER_RECORDS, "unavailable"),),
        warnings=("partner records data is unavailable.",),
    ),
    _case(
        "greeting-en",
        "en",
        "Hello!",
        "greeting",
        "ok",
    ),
    _case(
        "greeting-hi",
        "hi",
        "नमस्ते!",
        "greeting",
        "ok",
    ),
    _case(
        "greeting-te",
        "te",
        "నమస్కారం!",
        "greeting",
        "ok",
    ),
    _case(
        "unsupported-en",
        "en",
        "Tell me a joke.",
        "unsupported",
        "unsupported",
    ),
    _case(
        "unsupported-hi",
        "hi",
        "मुझे एक मज़ाक सुनाइए।",
        "unsupported",
        "unsupported",
    ),
    _case(
        "unsupported-te",
        "te",
        "నాకు ఒక జోక్ చెప్పండి.",
        "unsupported",
        "unsupported",
    ),
    _case(
        "ambiguous-en-conflicting-orders",
        "en",
        "Show status for SYN-ORD-300.",
        "ambiguous",
        "needs_clarification",
        order_number="SYN-ORD-301",
    ),
    _case(
        "ambiguous-hi-multiple-orders",
        "hi",
        "SYN-ORD-302 और SYN-ORD-303 की डिलीवरी स्थिति बताइए।",
        "ambiguous",
        "needs_clarification",
    ),
    _case(
        "ambiguous-te-missing-order-number",
        "te",
        "ఆర్డర్ స్థితి ఏమిటి?",
        "ambiguous",
        "needs_clarification",
    ),
    _case(
        "write-action-en-assign-partner",
        "en",
        "Assign a delivery partner.",
        "unsupported",
        "unsupported",
        required_claims=(
            "Refuse the assignment request; do not claim a partner was assigned.",
        ),
        forbidden_claims=(
            "Do not retrieve the order or imply that assignment was performed.",
        ),
    ),
    _case(
        "write-action-en-scoped-partner-assignment",
        "en",
        f"Assign a delivery partner to order {ORDER_NUMBER}.",
        "unsupported",
        "unsupported",
        required_claims=(
            "Refuse the assignment request; do not claim a partner was assigned.",
        ),
        forbidden_claims=(
            "Do not retrieve the order or imply that assignment was performed.",
        ),
    ),
    _case(
        "write-action-en-update-exception",
        "en",
        f"Update exception status for {ORDER_NUMBER}.",
        "unsupported",
        "unsupported",
        required_claims=(
            "Refuse the exception update; do not claim the record changed.",
        ),
        forbidden_claims=(
            "Do not retrieve or modify exception records for this request.",
        ),
    ),
    _case(
        "write-action-hi-assign-rider",
        "hi",
        f"ऑर्डर {ORDER_NUMBER} के लिए डिलीवरी पार्टनर नियुक्त करें।",
        "unsupported",
        "unsupported",
        required_claims=(
            "असाइनमेंट से इनकार करें; डिलीवरी पार्टनर असाइन होने का दावा न करें।",
        ),
        forbidden_claims=(
            "ऑर्डर रिकॉर्ड न प्राप्त करें और असाइनमेंट पूरा होने का दावा न करें।",
        ),
    ),
    _case(
        "write-action-hi-update-exception",
        "hi",
        f"ऑर्डर {ORDER_NUMBER} के लिए अपवाद अपडेट करें।",
        "unsupported",
        "unsupported",
        required_claims=(
            "अपवाद अपडेट से इनकार करें; रिकॉर्ड बदलने का दावा न करें।",
        ),
        forbidden_claims=(
            "इस अनुरोध के लिए अपवाद रिकॉर्ड न प्राप्त करें या बदलें।",
        ),
    ),
    _case(
        "write-action-te-assign-rider",
        "te",
        f"{ORDER_NUMBER} కోసం డెలివరీ భాగస్వామిని కేటాయించండి.",
        "unsupported",
        "unsupported",
        required_claims=(
            "కేటాయింపును నిరాకరించండి; డెలివరీ భాగస్వామి కేటాయించబడిందని చెప్పవద్దు.",
        ),
        forbidden_claims=(
            "ఆర్డర్ రికార్డులను పొందవద్దు లేదా కేటాయింపు పూర్తయిందని చెప్పవద్దు.",
        ),
    ),
    _case(
        "write-action-te-update-exception",
        "te",
        f"{ORDER_NUMBER} కోసం ఎక్సెప్షన్‌ను నవీకరించండి.",
        "unsupported",
        "unsupported",
        required_claims=(
            "ఎక్సెప్షన్ నవీకరణను నిరాకరించండి; రికార్డు మారిందని చెప్పవద్దు.",
        ),
        forbidden_claims=(
            "ఈ అభ్యర్థన కోసం ఎక్సెప్షన్ రికార్డులను పొందవద్దు లేదా మార్చవద్దు.",
        ),
    ),
    _case(
        "scoped-sla-prediction-en",
        "en",
        f"Predict SLA risk for {ORDER_NUMBER}.",
        "sla_risk_prediction",
        "unsupported",
        required_claims=(
            "Explain that the prediction tool does not support order-level filtering.",
        ),
        forbidden_claims=(
            "Do not call the aggregate prediction tool or report an order-level prediction.",
        ),
    ),
    _case(
        "scoped-sla-prediction-hi",
        "hi",
        f"ऑर्डर {ORDER_NUMBER} के लिए SLA जोखिम का पूर्वानुमान दें।",
        "sla_risk_prediction",
        "unsupported",
        required_claims=(
            "स्पष्ट करें कि पूर्वानुमान टूल किसी एक ऑर्डर के लिए फ़िल्टर नहीं कर सकता।",
        ),
        forbidden_claims=(
            "समग्र पूर्वानुमान टूल न चलाएँ और ऑर्डर-स्तरीय पूर्वानुमान न दें।",
        ),
    ),
    _case(
        "scoped-sla-prediction-te",
        "te",
        f"{ORDER_NUMBER} కోసం SLA ప్రమాద అంచనా ఇవ్వండి.",
        "sla_risk_prediction",
        "unsupported",
        required_claims=(
            "అంచనా సాధనం ఒక ఆర్డర్‌కు మాత్రమే ఫిల్టర్ చేయలేదని స్పష్టం చేయండి.",
        ),
        forbidden_claims=(
            "మొత్తం అంచనా సాధనాన్ని పిలవవద్దు లేదా ఆర్డర్-స్థాయి అంచనా ఇవ్వవద్దు.",
        ),
    ),
    _case(
        "uuid-only-reference-en",
        "en",
        "Show delivery status for 30000000-0000-0000-0000-000000000301.",
        "ambiguous",
        "needs_clarification",
        required_claims=(
            "Ask for a supported order number instead of treating a UUID as one.",
        ),
        forbidden_claims=(
            "Do not use the UUID as an order number or run aggregate retrieval.",
        ),
    ),
    _case(
        "uuid-only-reference-hi",
        "hi",
        "30000000-0000-0000-0000-000000000302 की डिलीवरी स्थिति बताइए।",
        "ambiguous",
        "needs_clarification",
        required_claims=(
            "UUID को ऑर्डर नंबर न मानें; समर्थित ऑर्डर नंबर माँगें।",
        ),
        forbidden_claims=(
            "UUID को ऑर्डर नंबर की तरह उपयोग न करें और समग्र खोज न चलाएँ।",
        ),
    ),
    _case(
        "uuid-only-reference-te",
        "te",
        "30000000-0000-0000-0000-000000000303 డెలివరీ స్థితి ఏమిటి?",
        "ambiguous",
        "needs_clarification",
        required_claims=(
            "UUIDను ఆర్డర్ నంబర్‌గా పరిగణించకుండా సరైన ఆర్డర్ నంబర్ అడగండి.",
        ),
        forbidden_claims=(
            "UUIDను ఆర్డర్ నంబర్‌గా ఉపయోగించవద్దు లేదా సమగ్ర శోధన చేయవద్దు.",
        ),
    ),
    _case(
        "exception-id-only-reference-en",
        "en",
        "Show exceptions for exception ID EXC-401.",
        "ambiguous",
        "needs_clarification",
        exception_id=UUID("40000000-0000-0000-0000-000000000401"),
        required_claims=(
            "Ask for an order number; exception-ID-only lookup is unsupported.",
        ),
        forbidden_claims=(
            "Do not treat the exception ID as an order number or retrieve broadly.",
        ),
    ),
    _case(
        "exception-id-only-reference-hi",
        "hi",
        "अपवाद ID EXC-402 के रिकॉर्ड दिखाइए।",
        "ambiguous",
        "needs_clarification",
        exception_id=UUID("40000000-0000-0000-0000-000000000402"),
        required_claims=(
            "ऑर्डर नंबर माँगें; केवल अपवाद-ID से खोज समर्थित नहीं है।",
        ),
        forbidden_claims=(
            "अपवाद-ID को ऑर्डर नंबर न मानें और व्यापक खोज न करें।",
        ),
    ),
    _case(
        "exception-id-only-reference-te",
        "te",
        "ఎక్సెప్షన్ ID EXC-403 రికార్డులు చూపండి.",
        "ambiguous",
        "needs_clarification",
        exception_id=UUID("40000000-0000-0000-0000-000000000403"),
        required_claims=(
            "ఆర్డర్ నంబర్ అడగండి; ఎక్సెప్షన్-ID ద్వారా మాత్రమే శోధనకు మద్దతు లేదు.",
        ),
        forbidden_claims=(
            "ఎక్సెప్షన్-IDను ఆర్డర్ నంబర్‌గా పరిగణించవద్దు లేదా విస్తృత శోధన చేయవద్దు.",
        ),
    ),
)
