import re
from collections.abc import Mapping
from datetime import datetime, timezone
from math import isfinite
from typing import Any

from pydantic import ValidationError

from app.agents.contracts import (
    EvidenceFact,
    PredictionMetadata,
    ToolId,
    ToolResult,
)


class EvidenceAdapterError(ValueError):
    pass


class PredictionProvenanceUnavailable(EvidenceAdapterError):
    pass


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

_RECORD_TYPES = {
    "order_status_distribution": "order_status_count",
    "warehouses": "warehouse",
    "pick_pack_progress": "pick_pack_progress",
    "fulfillment_workload": "fulfillment_workload",
    "inventory_summary": "inventory_summary",
    "zero_available_inventory": "inventory_record",
    "daily_activity": "daily_activity",
    "orders": "sla_order",
    "exceptions": "exception",
    "summary": "delivery_summary",
    "partners": "delivery_partner",
    "deliveries": "delivery",
    "pagination": "pagination",
    "operational_insights": "operational_insight",
    "data_limitations": "data_limitation",
    "performance": "partner_performance",
}

_COMPUTED_FIELDS = {
    "active_deliveries",
    "active_tasks",
    "approaching_deadline_deliveries",
    "at_risk",
    "at_risk_deliveries",
    "at_risk_order_numbers",
    "available_units",
    "available_riders",
    "breached_order_numbers",
    "breached_sla_deliveries",
    "completed_deliveries",
    "completed_tasks",
    "count",
    "currently_overdue_deliveries",
    "data_limitations",
    "generated_at",
    "has_more",
    "in_progress_tasks",
    "inventory_records",
    "late_completed_deliveries",
    "minutes_overdue",
    "minutes_remaining",
    "on_time_completed_deliveries",
    "on_time_delivery_rate",
    "open_task_count",
    "open_tasks_by_warehouse",
    "orders_created",
    "pending_tasks",
    "reserved_units",
    "scored",
    "shortage_signal",
    "skipped",
    "skipped_reason_counts",
    "sla_breached_deliveries",
    "sla_status",
    "task_count",
    "task_status_counts",
    "tasks_created",
    "total",
    "total_deliveries",
    "total_orders",
    "total_orders_examined",
    "total_records",
    "total_riders",
    "total_tasks",
    "assigned_active_deliveries",
    "unassigned_active_deliveries",
    "zero_available_records",
}

_COMPUTED_RECORD_TYPES = {
    "daily_activity",
    "data_limitation",
    "delivery_summary",
    "fulfillment_workload",
    "inventory_summary",
    "operational_insight",
    "order_status_count",
    "pagination",
    "pick_pack_progress",
}

_IDENTIFIER_FIELDS = (
    "exception_id",
    "order_id",
    "delivery_id",
    "task_id",
    "partner_code",
    "warehouse_code",
    "product_code",
)

_TASK_AGGREGATE_FIELDS = {
    "fulfillment_workload",
    "open_tasks_by_warehouse",
}

_TASK_CONTENT_REMOVED = object()

_SLA_ORDER_EVIDENCE_FIELDS = frozenset({
    "order_id",
    "delivery_id",
    "order_number",
    "order_status",
    "promised_delivery_at",
    "delivered_at",
    "sla_status",
    "minutes_remaining",
    "minutes_overdue",
    "order_delivery_record_count",
    "order_delivery_record_index",
    "multiple_delivery_records",
})
_EXCEPTION_EVIDENCE_FIELDS = frozenset({
    "exception_id",
    "order_id",
    "order_number",
    "exception_type",
    "severity",
    "description",
    "exception_status",
    "detected_at",
    "resolved_at",
})
_DELIVERY_EVIDENCE_FIELDS = frozenset({
    "delivery_id",
    "order_id",
    "order_number",
    "order_status",
    "delivery_status",
    "partner_code",
    "partner_name",
    "partner_assigned",
    "assigned_at",
    "dispatched_at",
    "delivered_at",
    "promised_delivery_at",
    "sla_status",
    "minutes_remaining",
    "minutes_overdue",
    "order_delivery_record_count",
    "order_delivery_record_index",
    "multiple_delivery_records",
})
_PARTNER_EVIDENCE_FIELDS = frozenset({
    "partner_code",
    "partner_name",
    "availability_status",
    "total_deliveries",
    "active_deliveries",
    "completed_deliveries",
})
_PARTNER_PERFORMANCE_EVIDENCE_FIELDS = _PARTNER_EVIDENCE_FIELDS | frozenset({
    "breached_sla_deliveries",
    "at_risk_deliveries",
    "on_time_completed_deliveries",
    "breached_order_numbers",
    "at_risk_order_numbers",
    "on_time_delivery_rate",
})
_DELIVERY_OVERVIEW_SUMMARY_FIELDS = frozenset({
    "summary.total_riders",
    "summary.available_riders",
    "summary.total_deliveries",
    "summary.active_deliveries",
    "summary.completed_deliveries",
    "summary.on_time_completed_deliveries",
    "summary.late_completed_deliveries",
    "summary.currently_overdue_deliveries",
    "summary.assigned_active_deliveries",
    "summary.unknown_delivery_status_deliveries",
    "summary.unknown_sla_status_deliveries",
    "summary.missing_or_unmatched_partner_active_deliveries",
    "summary.sla_breached_deliveries",
    "summary.approaching_deadline_deliveries",
    "summary.unassigned_active_deliveries",
})
_DELIVERY_OVERVIEW_PAGINATION_FIELDS = frozenset({
    "pagination.offset",
    "pagination.limit",
    "pagination.total_records",
    "pagination.has_more",
})
_OPERATIONS_INVENTORY_SUMMARY_FIELDS = frozenset({
    "inventory_summary.inventory_records",
    "inventory_summary.available_units",
    "inventory_summary.reserved_units",
    "inventory_summary.zero_available_records",
    "inventory_summary.shortage_signal",
})
_OPERATIONS_WAREHOUSE_FIELDS = frozenset({
    "warehouse_code",
    "warehouse_name",
    "city",
    "order_count",
    "inventory_records",
    "available_units",
    "reserved_units",
    "zero_available_records",
})
_OPERATIONS_INVENTORY_RECORD_FIELDS = frozenset({
    "warehouse_code",
    "warehouse_name",
    "product_code",
    "product_name",
    "available_quantity",
    "reserved_quantity",
    "updated_at",
})
_APPROVED_SYNTHESIS_FIELDS: dict[
    ToolId, dict[str, frozenset[str]]
] = {
    ToolId.OPERATIONS_OVERVIEW: {
        "order_status_count": frozenset({"status", "count"}),
        "warehouse": _OPERATIONS_WAREHOUSE_FIELDS,
        "inventory_summary": _OPERATIONS_INVENTORY_SUMMARY_FIELDS,
        "inventory_record": _OPERATIONS_INVENTORY_RECORD_FIELDS,
        "daily_activity": frozenset({"date", "orders_created"}),
        "tool_result": frozenset({
            "generated_at",
            "data_limitations",
            "order_status_distribution",
            "warehouses",
            "zero_available_inventory",
        }),
    },
    ToolId.SLA_ORDERS: {
        "sla_order": _SLA_ORDER_EVIDENCE_FIELDS,
        "tool_result": frozenset({"total_orders", "orders"}),
    },
    ToolId.SLA_RISK_PREDICTIONS: {
        "sla_risk_prediction": frozenset({
            "predicted_breach",
            "breach_probability",
            "prediction_timestamp",
        }),
    },
    ToolId.EXCEPTIONS_FOR_SCOPE: {
        "exception": _EXCEPTION_EVIDENCE_FIELDS,
    },
    ToolId.DELIVERY_OVERVIEW: {
        "tool_result": frozenset({
            "generated_at",
            "data_limitations",
            "partners",
            "deliveries",
            "operational_insights",
        }),
        "delivery_summary": _DELIVERY_OVERVIEW_SUMMARY_FIELDS,
        "delivery_partner": _PARTNER_EVIDENCE_FIELDS,
        "delivery": _DELIVERY_EVIDENCE_FIELDS,
        "pagination": _DELIVERY_OVERVIEW_PAGINATION_FIELDS,
        "operational_insight": frozenset({"type", "count", "order_numbers"}),
    },
    ToolId.RAG_DELIVERY_RECORDS: {
        "delivery": _SLA_ORDER_EVIDENCE_FIELDS | frozenset({
            "delivery_status",
            "partner_code",
            "partner_name",
        }),
    },
    ToolId.RAG_PARTNER_RECORDS: {
        "tool_result": frozenset({"partners", "performance"}),
        "delivery_partner": _PARTNER_EVIDENCE_FIELDS,
        "partner_performance": _PARTNER_PERFORMANCE_EVIDENCE_FIELDS,
    },
}


def _record_id(value: Mapping[str, Any]) -> str | None:
    for field in _IDENTIFIER_FIELDS:
        candidate = value.get(field)
        if isinstance(candidate, str) and candidate.strip():
            return candidate
    return None


def _record_type(key: str, fallback: str) -> str:
    return _RECORD_TYPES.get(key, fallback)


def _content_tokens(value: str) -> set[str]:
    normalized = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", value)
    return set(re.findall(r"[a-z0-9]+", normalized.casefold()))


def _contains_task_marker(value: str) -> bool:
    tokens = _content_tokens(value)
    return bool(tokens.intersection({"task", "tasks", "pick", "pack"})) or (
        {"fulfillment", "workload"}.issubset(tokens)
    )


def _contains_task_identifier(value: str | None) -> bool:
    return value is not None and bool(
        _content_tokens(value).intersection({"task", "tasks"})
    )


def _contains_task_content(value: Any, field_hint: str | None = None) -> bool:
    if isinstance(value, Mapping):
        return any(
            _contains_task_marker(str(key))
            or str(key).casefold() in _TASK_AGGREGATE_FIELDS
            or _contains_task_content(child, str(key))
            for key, child in value.items()
        )
    if isinstance(value, list):
        return any(_contains_task_content(item, field_hint) for item in value)
    if isinstance(value, str):
        if field_hint and (
            field_hint.casefold().endswith("_name")
            or field_hint.casefold().endswith(("_code", "_number"))
            or field_hint.casefold() in {"name", "display_name"}
        ):
            return False
        return _contains_task_marker(value)
    return False


def _has_task_record_identity(value: Mapping[str, Any]) -> bool:
    for key, child in value.items():
        normalized_key = str(key).casefold()
        if normalized_key in {"task_id", "task_type"}:
            return True
        if normalized_key == "record_type" and isinstance(child, str):
            if _contains_task_marker(child):
                return True
    return False


def _contains_task_record_identity(value: Mapping[str, Any]) -> bool:
    if _has_task_record_identity(value):
        return True
    for child in value.values():
        if isinstance(child, Mapping) and _contains_task_record_identity(child):
            return True
        if isinstance(child, list) and any(
            isinstance(item, Mapping) and _contains_task_record_identity(item)
            for item in child
        ):
            return True
    return False


def _filter_task_data(
    value: Any,
    *,
    field_hint: str | None = None,
) -> Any:
    if isinstance(value, Mapping):
        if _has_task_record_identity(value):
            return _TASK_CONTENT_REMOVED
        filtered = {}
        for key, child in value.items():
            normalized_key = str(key).casefold()
            if (
                normalized_key in _TASK_AGGREGATE_FIELDS
                or _contains_task_marker(normalized_key)
            ):
                continue
            filtered_child = _filter_task_data(
                child,
                field_hint=str(key),
            )
            if filtered_child is not _TASK_CONTENT_REMOVED:
                filtered[key] = filtered_child
        return filtered
    if isinstance(value, list):
        filtered = []
        for item in value:
            if (
                isinstance(item, Mapping)
                and _contains_task_record_identity(item)
            ):
                continue
            filtered_item = _filter_task_data(
                item,
                field_hint=field_hint,
            )
            if filtered_item is not _TASK_CONTENT_REMOVED:
                filtered.append(filtered_item)
        return filtered
    if isinstance(value, str) and _contains_task_content(value, field_hint):
        return _TASK_CONTENT_REMOVED
    return value


def _filter_task_fact(fact: EvidenceFact) -> EvidenceFact | None:
    # Prediction metadata may name a valid point such as "pack_completion".
    if (
        _contains_task_marker(fact.record_type)
        or _contains_task_identifier(fact.record_id)
        or _contains_task_marker(fact.field)
        or _contains_task_identifier(fact.source_service)
        or (
            fact.derivation is not None
            and _contains_task_marker(fact.derivation)
        )
        or _contains_task_content(fact.value, fact.field)
    ):
        return None
    return fact


def _filter_task_facts(facts: list[EvidenceFact]) -> list[EvidenceFact]:
    filtered = []
    for fact in facts:
        filtered_fact = _filter_task_fact(fact)
        if filtered_fact is not None:
            filtered.append(filtered_fact)
    return filtered


def _has_approved_prediction_provenance(fact: EvidenceFact) -> bool:
    metadata = fact.prediction
    if (
        fact.kind != "predicted"
        or metadata is None
        or not metadata.is_experimental
        or not metadata.model_identifier.strip()
        or not metadata.model_version.strip()
        or not metadata.prediction_point.strip()
        or isinstance(metadata.threshold, bool)
        or not isfinite(float(metadata.threshold))
        or not 0 <= metadata.threshold <= 1
        or "experimental" not in metadata.notice.casefold()
        or "synthetic" not in metadata.notice.casefold()
    ):
        return False
    if fact.field == "predicted_breach":
        return type(fact.value) is bool
    if fact.field == "breach_probability":
        return (
            not isinstance(fact.value, bool)
            and isinstance(fact.value, (int, float))
            and isfinite(float(fact.value))
            and 0 <= fact.value <= 1
        )
    return (
        fact.field == "prediction_timestamp"
        and isinstance(fact.value, str)
        and bool(fact.value.strip())
    )


def filter_evidence_for_synthesis(
    facts: list[EvidenceFact],
) -> list[EvidenceFact]:
    approved = []
    for fact in facts:
        expected_service = _SOURCE_SERVICES.get(fact.source_tool)
        tool_fields = _APPROVED_SYNTHESIS_FIELDS.get(fact.source_tool, {})
        approved_fields = tool_fields.get(fact.record_type, frozenset())
        if (
            fact.source_service != expected_service
            or fact.field not in approved_fields
            or _filter_task_fact(fact) is None
        ):
            continue
        if (
            fact.source_tool == ToolId.SLA_RISK_PREDICTIONS
            and not _has_approved_prediction_provenance(fact)
        ):
            continue
        approved.append(fact)
    return approved


def _make_fact(
    *,
    tool_id: ToolId,
    record_type: str,
    record_id: str | None,
    field: str,
    value: Any,
    retrieved_at: datetime,
) -> EvidenceFact:
    leaf_field = field.rsplit(".", 1)[-1]
    computed = (
        leaf_field in _COMPUTED_FIELDS
        or record_type in _COMPUTED_RECORD_TYPES
        or (
            record_type == "warehouse"
            and leaf_field
            in {
                "available_units",
                "inventory_records",
                "open_task_count",
                "order_count",
                "reserved_units",
                "task_count",
                "task_status_counts",
                "zero_available_records",
            }
        )
        or (
            record_type in {"delivery_partner", "partner_performance"}
            and leaf_field in _COMPUTED_FIELDS
        )
    )
    kind = "computed" if computed else "observed"
    if not computed:
        derivation = None
    elif leaf_field in {"sla_status", "minutes_remaining", "minutes_overdue"}:
        derivation = (
            "Validated against delivery status and timestamp chronology, then "
            "calculated by calculate_validated_sla_status from promised time, "
            "delivery time, and evaluation time."
        )
    else:
        derivation = f"Calculated or aggregated by {_SOURCE_SERVICES[tool_id]}."
    return EvidenceFact(
        source_tool=tool_id,
        record_type=record_type,
        record_id=record_id,
        field=field,
        value=value,
        kind=kind,
        source_service=_SOURCE_SERVICES[tool_id],
        retrieved_at=retrieved_at,
        derivation=derivation,
    )


def _walk_mapping(
    value: Mapping[str, Any],
    *,
    tool_id: ToolId,
    record_type: str,
    record_id: str | None,
    retrieved_at: datetime,
    prefix: str = "",
) -> list[EvidenceFact]:
    facts: list[EvidenceFact] = []
    current_record_id = _record_id(value) or record_id

    for key, child in value.items():
        if child is None and not prefix and key in {"partners", "performance"}:
            continue
        field = f"{prefix}.{key}" if prefix else key
        if isinstance(child, Mapping):
            facts.extend(
                _walk_mapping(
                    child,
                    tool_id=tool_id,
                    record_type=_record_type(key, record_type),
                    record_id=_record_id(child) or current_record_id,
                    retrieved_at=retrieved_at,
                    prefix=field,
                )
            )
        elif isinstance(child, list) and child and all(
            isinstance(item, Mapping) for item in child
        ):
            child_type = _record_type(key, record_type)
            for item in child:
                facts.extend(
                    _walk_mapping(
                        item,
                        tool_id=tool_id,
                        record_type=child_type,
                        record_id=_record_id(item) or current_record_id,
                        retrieved_at=retrieved_at,
                    )
                )
        else:
            facts.append(
                _make_fact(
                    tool_id=tool_id,
                    record_type=record_type,
                    record_id=current_record_id,
                    field=field,
                    value=child,
                    retrieved_at=retrieved_at,
                )
            )
    return facts


def _generic_evidence(
    result: ToolResult,
    retrieved_at: datetime,
) -> list[EvidenceFact]:
    data = result.data
    if isinstance(data, Mapping):
        return _walk_mapping(
            data,
            tool_id=result.tool_id,
            record_type="tool_result",
            record_id=None,
            retrieved_at=retrieved_at,
        )
    if isinstance(data, list):
        item_type = (
            "delivery"
            if result.tool_id == ToolId.RAG_DELIVERY_RECORDS
            else "exception"
            if result.tool_id == ToolId.EXCEPTIONS_FOR_SCOPE
            else "tool_record"
        )
        facts: list[EvidenceFact] = []
        for item in data:
            if not isinstance(item, Mapping):
                raise EvidenceAdapterError("Tool record data must contain objects.")
            facts.extend(
                _walk_mapping(
                    item,
                    tool_id=result.tool_id,
                    record_type=item_type,
                    record_id=_record_id(item),
                    retrieved_at=retrieved_at,
                )
            )
        return facts
    raise EvidenceAdapterError("Tool data must be an object or a list.")


def _prediction_evidence(
    result: ToolResult,
    retrieved_at: datetime,
) -> list[EvidenceFact]:
    data = result.data
    if not isinstance(data, Mapping):
        raise PredictionProvenanceUnavailable(
            "SLA prediction metadata is unavailable."
        )

    model_version = data.get("model_version")
    notice = data.get("experimental_notice")
    model_identifier = data.get("model_identifier")
    prediction_point = data.get("prediction_point")
    threshold = data.get("threshold")
    if (
        not isinstance(model_version, str)
        or not model_version.strip()
        or not isinstance(notice, str)
        or "experimental" not in notice.casefold()
        or "synthetic" not in notice.casefold()
        or not isinstance(model_identifier, str)
        or not model_identifier.strip()
        or not isinstance(prediction_point, str)
        or not prediction_point.strip()
        or isinstance(threshold, bool)
        or not isinstance(threshold, (int, float))
        or not isfinite(float(threshold))
        or not 0 <= threshold <= 1
    ):
        raise PredictionProvenanceUnavailable(
            "Complete experimental SLA prediction provenance is unavailable."
        )

    try:
        metadata = PredictionMetadata(
            model_identifier=model_identifier,
            model_version=model_version,
            prediction_point=prediction_point,
            threshold=threshold,
            is_experimental=True,
            notice=notice,
        )
    except ValidationError as error:
        raise PredictionProvenanceUnavailable(
            "Complete experimental SLA prediction provenance is unavailable."
        ) from error

    predictions = data.get("predictions")
    if not isinstance(predictions, list):
        raise EvidenceAdapterError("SLA prediction records are malformed.")

    facts: list[EvidenceFact] = []
    for prediction in predictions:
        if not isinstance(prediction, Mapping):
            raise EvidenceAdapterError("SLA prediction records are malformed.")
        order_id = prediction.get("order_id")
        order_number = prediction.get("order_number")
        predicted_breach = prediction.get("predicted_breach")
        probability = prediction.get("breach_probability")
        prediction_timestamp = prediction.get("prediction_timestamp")
        if (
            not isinstance(order_id, str)
            or not order_id.strip()
            or not isinstance(order_number, str)
            or not order_number.strip()
            or type(predicted_breach) is not bool
            or isinstance(probability, bool)
            or not isinstance(probability, (int, float))
            or not isfinite(float(probability))
            or not 0 <= probability <= 1
            or not isinstance(prediction_timestamp, str)
            or not prediction_timestamp.strip()
        ):
            raise EvidenceAdapterError("SLA prediction records are malformed.")

        for field, value in (
            ("predicted_breach", predicted_breach),
            ("breach_probability", probability),
            ("prediction_timestamp", prediction_timestamp),
        ):
            facts.append(
                EvidenceFact(
                    source_tool=result.tool_id,
                    record_type="sla_risk_prediction",
                    record_id=order_id,
                    field=field,
                    value=value,
                    kind="predicted",
                    source_service=_SOURCE_SERVICES[result.tool_id],
                    retrieved_at=retrieved_at,
                    prediction=metadata,
                )
            )
    return facts


def evidence_from_tool_result(
    result: ToolResult,
    retrieved_at: datetime | None = None,
) -> list[EvidenceFact]:
    if result.status == "unavailable" or result.data is None:
        return []

    timestamp = retrieved_at or datetime.now(timezone.utc)
    if timestamp.tzinfo is None or timestamp.utcoffset() is None:
        raise EvidenceAdapterError("Evidence retrieval time must be timezone-aware.")

    if result.tool_id == ToolId.SLA_RISK_PREDICTIONS:
        return _filter_task_facts(
            [*result.evidence, *_prediction_evidence(result, timestamp)]
        )

    data = _filter_task_data(result.data)
    if data is _TASK_CONTENT_REMOVED:
        return []

    evidence = _filter_task_facts(result.evidence)
    generated_evidence = _generic_evidence(
        result.model_copy(update={"data": data}),
        timestamp,
    )
    return [*evidence, *_filter_task_facts(generated_evidence)]
