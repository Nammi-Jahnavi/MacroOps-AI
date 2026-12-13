import logging
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime
from types import MappingProxyType
from typing import Literal

from fastapi.encoders import jsonable_encoder
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    TypeAdapter,
    ValidationError,
    field_validator,
)
from sqlalchemy.orm import Session

from app.agents.contracts import ToolId
from app.agents.contracts import ToolResult
from app.api.routes.sla import get_orders_sla
from app.services import (
    delivery_management_service,
    operations_service,
    retrieval_service,
    sla_risk_service,
)


logger = logging.getLogger(__name__)


class EmptyToolArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ExceptionsForScopeArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")

    order_number: str = Field(min_length=1, max_length=50)

    @field_validator("order_number")
    @classmethod
    def normalize_order_number(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Order number cannot be empty.")
        return value


class DeliveryOverviewArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")

    offset: int = Field(default=0, ge=0, strict=True)
    limit: int = Field(default=50, ge=1, le=200, strict=True)


class RagDeliveryRecordsArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")

    order_number: str | None = Field(default=None, min_length=1, max_length=50)

    @field_validator("order_number")
    @classmethod
    def normalize_order_number(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError("Order number cannot be empty.")
        return value


class UnknownToolError(ValueError):
    pass


class InvalidToolArgumentsError(ValueError):
    pass


class MalformedToolResponseError(ValueError):
    pass


@dataclass(frozen=True)
class ToolCall:
    tool_id: ToolId | str
    arguments: Mapping[str, object]


@dataclass(frozen=True)
class PartialToolData:
    data: object
    warnings: tuple[str, ...]
    error_code: str


ToolHandler = Callable[[Session, BaseModel], object]


@dataclass(frozen=True)
class ToolSpec:
    arguments_model: type[BaseModel]
    handler: ToolHandler
    read_only: Literal[True] = True


def _operations_overview(db: Session, _: BaseModel) -> object:
    return operations_service.get_operations_overview(db)


def _sla_orders(db: Session, _: BaseModel) -> object:
    return get_orders_sla(db=db)


def _sla_risk_predictions(db: Session, _: BaseModel) -> object:
    return sla_risk_service.predict_sla_risk(db)


def _exceptions_for_scope(
    db: Session,
    arguments: BaseModel,
) -> object:
    validated = ExceptionsForScopeArguments.model_validate(arguments)
    return retrieval_service.retrieve_exception_data(
        db,
        order_number=validated.order_number,
    )


def _delivery_overview(db: Session, arguments: BaseModel) -> object:
    validated = DeliveryOverviewArguments.model_validate(arguments)
    return delivery_management_service.get_delivery_management_overview(
        db,
        offset=validated.offset,
        limit=validated.limit,
    )


def _rag_delivery_records(db: Session, arguments: BaseModel) -> object:
    validated = RagDeliveryRecordsArguments.model_validate(arguments)
    return retrieval_service.retrieve_delivery_data(
        db,
        order_number=validated.order_number,
    )


def _rag_partner_records(db: Session, _: BaseModel) -> object:
    partners = None
    performance = None
    failures = []

    try:
        partners = retrieval_service.retrieve_delivery_partner_data(db)
    except Exception as error:
        logger.exception("Partner record retrieval failed.")
        failures.append(("partners", error))

    try:
        performance = retrieval_service.retrieve_partner_performance_data(db)
    except Exception as error:
        logger.exception("Partner performance retrieval failed.")
        failures.append(("performance", error))

    if len(failures) == 2:
        raise RuntimeError("All partner retrieval sources failed.") from failures[0][1]

    data = {
        "partners": partners,
        "performance": performance,
    }
    if failures:
        failed_source = failures[0][0]
        return PartialToolData(
            data=data,
            warnings=(f"{failed_source} data is unavailable.",),
            error_code="partner_data_partial",
        )
    return data


_TOOL_SPECS: Mapping[ToolId, ToolSpec] = MappingProxyType({
    ToolId.OPERATIONS_OVERVIEW: ToolSpec(
        EmptyToolArguments,
        _operations_overview,
    ),
    ToolId.SLA_ORDERS: ToolSpec(
        EmptyToolArguments,
        _sla_orders,
    ),
    ToolId.SLA_RISK_PREDICTIONS: ToolSpec(
        EmptyToolArguments,
        _sla_risk_predictions,
    ),
    ToolId.EXCEPTIONS_FOR_SCOPE: ToolSpec(
        ExceptionsForScopeArguments,
        _exceptions_for_scope,
    ),
    ToolId.DELIVERY_OVERVIEW: ToolSpec(
        DeliveryOverviewArguments,
        _delivery_overview,
    ),
    ToolId.RAG_DELIVERY_RECORDS: ToolSpec(
        RagDeliveryRecordsArguments,
        _rag_delivery_records,
    ),
    ToolId.RAG_PARTNER_RECORDS: ToolSpec(
        EmptyToolArguments,
        _rag_partner_records,
    ),
})

_JSON_VALUE_ADAPTER = TypeAdapter(JsonValue)

_REQUIRED_FIELDS = {
    ToolId.OPERATIONS_OVERVIEW: {
        "generated_at",
        "order_status_distribution",
        "warehouses",
        "pick_pack_progress",
        "fulfillment_workload",
        "inventory_summary",
        "zero_available_inventory",
        "daily_activity",
        "data_limitations",
    },
    ToolId.SLA_ORDERS: {"total_orders", "orders"},
    ToolId.SLA_RISK_PREDICTIONS: {
        "model_identifier",
        "prediction_point",
        "threshold",
        "total_orders_examined",
        "scored",
        "skipped",
        "skipped_reason_counts",
        "predictions",
        "experimental_notice",
    },
    ToolId.DELIVERY_OVERVIEW: {
        "generated_at",
        "summary",
        "partners",
        "deliveries",
        "pagination",
        "operational_insights",
        "data_limitations",
    },
}

_SLA_ORDER_FIELDS = {
    "order_id",
    "order_number",
    "order_status",
    "promised_delivery_at",
    "delivered_at",
    "sla_status",
    "minutes_remaining",
    "minutes_overdue",
}
_EXCEPTION_FIELDS = {
    "exception_id",
    "order_id",
    "order_number",
    "exception_type",
    "severity",
    "description",
    "exception_status",
    "detected_at",
    "resolved_at",
}
_DELIVERY_FIELDS = {
    "order_id",
    "order_number",
    "order_status",
    "delivery_status",
    "promised_delivery_at",
    "delivered_at",
    "sla_status",
    "minutes_remaining",
    "minutes_overdue",
    "partner_code",
    "partner_name",
}
_PARTNER_FIELDS = {
    "partner_code",
    "partner_name",
    "availability_status",
    "total_deliveries",
    "active_deliveries",
    "completed_deliveries",
}
_PARTNER_PERFORMANCE_FIELDS = _PARTNER_FIELDS | {
    "breached_sla_deliveries",
    "at_risk_deliveries",
    "on_time_completed_deliveries",
    "breached_order_numbers",
    "at_risk_order_numbers",
    "on_time_delivery_rate",
}


def _require_mapping(
    value: object,
    required_fields: set[str],
    label: str,
) -> dict:
    if not isinstance(value, dict):
        raise MalformedToolResponseError(
            f"{label} response must be an object."
        )
    missing_fields = required_fields - value.keys()
    if missing_fields:
        raise MalformedToolResponseError(
            f"{label} response is missing required fields."
        )
    return value


def _validate_record_list(
    value: object,
    required_fields: set[str],
    label: str,
) -> list:
    if not isinstance(value, list):
        raise MalformedToolResponseError(
            f"{label} response must be a list."
        )
    for record in value:
        _require_mapping(record, required_fields, label)
    return value


def _require_text(value: object, label: str, *, nullable: bool = False) -> None:
    if nullable and value is None:
        return
    if not isinstance(value, str) or not value.strip():
        raise MalformedToolResponseError(f"{label} must be non-empty text.")


def _require_count(value: object, label: str, *, minimum: int = 0) -> None:
    if type(value) is not int or value < minimum:
        raise MalformedToolResponseError(
            f"{label} must be an integer of at least {minimum}."
        )


def _require_integer(value: object, label: str) -> None:
    if type(value) is not int:
        raise MalformedToolResponseError(f"{label} must be an integer.")


def _validate_count_map(value: object, label: str) -> dict:
    if not isinstance(value, dict):
        raise MalformedToolResponseError(f"{label} must be an object.")
    for key, count in value.items():
        _require_text(key, f"{label} key")
        _require_count(count, f"{label} count")
    return value


def _validate_fixed_text_list(
    value: object,
    count: int,
    label: str,
) -> list[str]:
    if not isinstance(value, list) or len(value) != count:
        raise MalformedToolResponseError(
            f"{label} must contain exactly {count} entries."
        )
    for item in value:
        _require_text(item, label)
    return value


def _validate_iso_date(value: object, label: str) -> None:
    _require_text(value, label)
    try:
        date.fromisoformat(value)
    except ValueError as error:
        raise MalformedToolResponseError(
            f"{label} must be an ISO date."
        ) from error


def _validate_iso_datetime(value: object, label: str, *, nullable: bool = False) -> None:
    if nullable and value is None:
        return
    _require_text(value, label)
    try:
        datetime.fromisoformat(value)
    except ValueError as error:
        raise MalformedToolResponseError(
            f"{label} must be an ISO timestamp."
        ) from error


def _validate_service_response(
    tool_id: ToolId,
    data: JsonValue,
    *,
    allow_partial_partner_data: bool = False,
) -> None:
    if tool_id == ToolId.OPERATIONS_OVERVIEW:
        result = _require_mapping(data, _REQUIRED_FIELDS[tool_id], "Operations")
        workload = _require_mapping(
            result["fulfillment_workload"],
            {
                "total_tasks",
                "pending_tasks",
                "in_progress_tasks",
                "completed_tasks",
                "open_tasks_by_warehouse",
            },
            "Operations fulfillment workload",
        )
        inventory = _require_mapping(
            result["inventory_summary"],
            {
                "inventory_records",
                "available_units",
                "reserved_units",
                "zero_available_records",
                "shortage_signal",
            },
            "Operations inventory summary",
        )
        _validate_iso_datetime(result["generated_at"], "Operations generation time")
        order_statuses = _validate_record_list(
            result["order_status_distribution"],
            {"status", "count"},
            "Order status distribution",
        )
        for item in order_statuses:
            _require_text(item["status"], "Order status")
            _require_count(item["count"], "Order status count", minimum=1)

        warehouses = _validate_record_list(
            result["warehouses"],
            {
                "warehouse_code",
                "warehouse_name",
                "city",
                "order_count",
                "task_count",
                "open_task_count",
                "task_status_counts",
                "inventory_records",
                "available_units",
                "reserved_units",
                "zero_available_records",
            },
            "Warehouse",
        )
        for warehouse in warehouses:
            _require_text(warehouse["warehouse_code"], "Warehouse code")
            _require_text(warehouse["warehouse_name"], "Warehouse name")
            _require_text(warehouse["city"], "Warehouse city", nullable=True)
            for field in (
                "order_count",
                "task_count",
                "open_task_count",
                "inventory_records",
                "available_units",
                "reserved_units",
                "zero_available_records",
            ):
                _require_count(warehouse[field], f"Warehouse {field}")
            task_status_counts = warehouse["task_status_counts"]
            if not isinstance(task_status_counts, dict):
                raise MalformedToolResponseError(
                    "Warehouse task status counts must be an object."
                )
            for task_type, counts in task_status_counts.items():
                _require_text(task_type, "Warehouse task type")
                _validate_count_map(counts, "Warehouse task status counts")

        task_progress = _validate_record_list(
            result["pick_pack_progress"],
            {"task_type", "total", "status_counts"},
            "Pick/pack progress",
        )
        for item in task_progress:
            _require_text(item["task_type"], "Pick/pack task type")
            _require_count(item["total"], "Pick/pack task total")
            status_counts = _validate_count_map(
                item["status_counts"],
                "Pick/pack status counts",
            )
            if sum(status_counts.values()) != item["total"]:
                raise MalformedToolResponseError(
                    "Pick/pack task total does not match its status counts."
                )

        open_tasks = _validate_record_list(
            workload["open_tasks_by_warehouse"],
            {"warehouse_code", "warehouse_name", "open_task_count"},
            "Open warehouse task",
        )
        for item in open_tasks:
            _require_text(item["warehouse_code"], "Warehouse code")
            _require_text(item["warehouse_name"], "Warehouse name")
            _require_count(item["open_task_count"], "Open task count", minimum=1)

        for field in (
            "total_tasks",
            "pending_tasks",
            "in_progress_tasks",
            "completed_tasks",
        ):
            _require_count(workload[field], f"Fulfillment {field}")
        if (
            workload["pending_tasks"]
            + workload["in_progress_tasks"]
            + workload["completed_tasks"]
            > workload["total_tasks"]
        ):
            raise MalformedToolResponseError(
                "Fulfillment task counts exceed the total."
            )

        for field in (
            "inventory_records",
            "available_units",
            "reserved_units",
            "zero_available_records",
        ):
            _require_count(inventory[field], f"Inventory {field}")
        if inventory["zero_available_records"] != len(
            result["zero_available_inventory"]
        ):
            raise MalformedToolResponseError(
                "Zero-available inventory count does not match its records."
            )
        zero_inventory = _validate_record_list(
            result["zero_available_inventory"],
            {
                "warehouse_code",
                "warehouse_name",
                "product_code",
                "product_name",
                "available_quantity",
                "reserved_quantity",
                "updated_at",
            },
            "Zero-available inventory",
        )
        for item in zero_inventory:
            for field in (
                "warehouse_code",
                "warehouse_name",
                "product_code",
                "product_name",
            ):
                _require_text(item[field], field.replace("_", " "))
            _require_count(item["available_quantity"], "Available quantity")
            if item["available_quantity"] != 0:
                raise MalformedToolResponseError(
                    "Zero-available inventory must have zero available quantity."
                )
            _require_count(item["reserved_quantity"], "Reserved quantity")
            _validate_iso_datetime(
                item["updated_at"],
                "Inventory update time",
                nullable=True,
            )

        daily_activity = _validate_record_list(
            result["daily_activity"],
            {"date", "orders_created", "tasks_created"},
            "Daily activity",
        )
        if len(daily_activity) != 7:
            raise MalformedToolResponseError(
                "Daily activity must contain the seven service-generated days."
            )
        for item in daily_activity:
            _validate_iso_date(item["date"], "Activity date")
            _require_count(item["orders_created"], "Orders created")
            _require_count(item["tasks_created"], "Tasks created")

        _validate_fixed_text_list(
            result["data_limitations"],
            3,
            "Operations data limitation",
        )
        return

    if tool_id == ToolId.SLA_ORDERS:
        result = _require_mapping(data, _REQUIRED_FIELDS[tool_id], "SLA orders")
        orders = _validate_record_list(
            result["orders"],
            _SLA_ORDER_FIELDS,
            "SLA order",
        )
        if (
            type(result["total_orders"]) is not int
            or result["total_orders"] < 0
            or result["total_orders"] != len(orders)
        ):
            raise MalformedToolResponseError(
                "SLA order count does not match the returned records."
            )
        return

    if tool_id == ToolId.SLA_RISK_PREDICTIONS:
        result = _require_mapping(
            data,
            _REQUIRED_FIELDS[tool_id],
            "SLA risk predictions",
        )
        predictions = _validate_record_list(
            result["predictions"],
            {
                "order_id",
                "order_number",
                "predicted_breach",
                "breach_probability",
                "prediction_timestamp",
            },
            "SLA prediction",
        )
        counts = (
            result["total_orders_examined"],
            result["scored"],
            result["skipped"],
        )
        if any(type(count) is not int or count < 0 for count in counts):
            raise MalformedToolResponseError(
                "SLA prediction counts must be non-negative integers."
            )
        if (
            len(predictions) != result["scored"]
            or result["scored"] + result["skipped"]
            != result["total_orders_examined"]
            or not isinstance(result["skipped_reason_counts"], dict)
            or not isinstance(result["model_identifier"], str)
            or not result["model_identifier"]
            or not isinstance(result["prediction_point"], str)
            or not result["prediction_point"]
            or type(result["threshold"]) not in {int, float}
            or not 0 <= result["threshold"] <= 1
            or not isinstance(result["experimental_notice"], str)
            or not result["experimental_notice"]
        ):
            raise MalformedToolResponseError(
                "SLA risk prediction response is inconsistent."
            )
        return

    if tool_id == ToolId.EXCEPTIONS_FOR_SCOPE:
        _validate_record_list(data, _EXCEPTION_FIELDS, "Exception")
        return

    if tool_id == ToolId.DELIVERY_OVERVIEW:
        result = _require_mapping(
            data,
            _REQUIRED_FIELDS[tool_id],
            "Delivery overview",
        )
        if (
            not isinstance(result["generated_at"], str)
            or not isinstance(result["summary"], dict)
            or not isinstance(result["partners"], list)
            or not isinstance(result["deliveries"], list)
            or not isinstance(result["pagination"], dict)
            or not isinstance(result["operational_insights"], list)
            or not isinstance(result["data_limitations"], list)
        ):
            raise MalformedToolResponseError(
                "Delivery overview response has invalid field types."
            )
        _require_mapping(
            result["summary"],
            {
                "total_riders",
                "available_riders",
                "total_deliveries",
                "active_deliveries",
                "completed_deliveries",
                "on_time_completed_deliveries",
                "sla_breached_deliveries",
                "approaching_deadline_deliveries",
                "unknown_delivery_status_deliveries",
                "unknown_sla_status_deliveries",
                "unassigned_active_deliveries",
                "assigned_active_deliveries",
                "missing_or_unmatched_partner_active_deliveries",
            },
            "Delivery summary",
        )
        _require_mapping(
            result["pagination"],
            {"offset", "limit", "total_records", "has_more"},
            "Delivery pagination",
        )
        summary = result["summary"]
        allowed_delivery_summary_fields = {
            "total_riders",
            "available_riders",
            "total_deliveries",
            "active_deliveries",
            "completed_deliveries",
            "on_time_completed_deliveries",
            "sla_breached_deliveries",
            "late_completed_deliveries",
            "currently_overdue_deliveries",
            "approaching_deadline_deliveries",
            "unknown_delivery_status_deliveries",
            "unknown_sla_status_deliveries",
            "unassigned_active_deliveries",
            "assigned_active_deliveries",
            "missing_or_unmatched_partner_active_deliveries",
        }
        unexpected_summary_fields = set(summary) - allowed_delivery_summary_fields
        if unexpected_summary_fields:
            raise MalformedToolResponseError(
                "Delivery summary has unexpected fields."
            )
        for field in (
            "total_riders",
            "available_riders",
            "total_deliveries",
            "active_deliveries",
            "completed_deliveries",
            "on_time_completed_deliveries",
            "sla_breached_deliveries",
            "approaching_deadline_deliveries",
            "unknown_delivery_status_deliveries",
            "unknown_sla_status_deliveries",
            "unassigned_active_deliveries",
            "assigned_active_deliveries",
            "missing_or_unmatched_partner_active_deliveries",
        ):
            _require_count(summary[field], f"Delivery summary {field}")
        for field in (
            "late_completed_deliveries",
            "currently_overdue_deliveries",
        ):
            if field in summary:
                _require_count(summary[field], f"Delivery summary {field}")
        partners = _validate_record_list(
            result["partners"],
            _PARTNER_FIELDS,
            "Delivery partner",
        )
        for partner in partners:
            _require_text(partner["partner_code"], "Partner code")
            _require_text(partner["partner_name"], "Partner name")
            _require_text(
                partner["availability_status"],
                "Partner availability status",
                nullable=True,
            )
            for field in (
                "total_deliveries",
                "active_deliveries",
                "completed_deliveries",
            ):
                _require_count(partner[field], f"Partner {field}")

        deliveries = _validate_record_list(
            result["deliveries"],
            {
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
            },
            "Delivery",
        )
        for delivery in deliveries:
            required_delivery_fields = {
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
            }
            if set(delivery) != required_delivery_fields:
                raise MalformedToolResponseError(
                    "Delivery response has missing or unexpected fields."
                )
            for field in ("delivery_id", "order_id", "order_number", "sla_status"):
                _require_text(delivery[field], f"Delivery {field}")
            for field in (
                "order_status",
                "delivery_status",
                "partner_code",
                "partner_name",
            ):
                _require_text(delivery[field], f"Delivery {field}", nullable=True)
            if type(delivery["partner_assigned"]) is not bool:
                raise MalformedToolResponseError(
                    "Delivery partner assignment must be boolean."
                )
            for field in ("assigned_at", "dispatched_at", "delivered_at"):
                _validate_iso_datetime(
                    delivery[field],
                    f"Delivery {field}",
                    nullable=True,
                )
            _validate_iso_datetime(
                delivery["promised_delivery_at"],
                "Delivery promised time",
                nullable=True,
            )
            if delivery["minutes_remaining"] is not None:
                _require_integer(
                    delivery["minutes_remaining"],
                    "Delivery minutes remaining",
                )
            _require_count(delivery["minutes_overdue"], "Delivery minutes overdue")
            record_count = delivery["order_delivery_record_count"]
            record_index = delivery["order_delivery_record_index"]
            multiple_records = delivery["multiple_delivery_records"]
            _require_count(
                record_count,
                "Delivery order record count",
                minimum=1,
            )
            _require_count(
                record_index,
                "Delivery order record index",
                minimum=1,
            )
            if record_index > record_count:
                raise MalformedToolResponseError(
                    "Delivery order record index exceeds the record count."
                )
            if type(multiple_records) is not bool:
                raise MalformedToolResponseError(
                    "Delivery multiple-record indicator must be boolean."
                )
            if multiple_records != (record_count > 1):
                raise MalformedToolResponseError(
                    "Delivery multiple-record indicator is inconsistent."
                )

        pagination = result["pagination"]
        _require_count(pagination["offset"], "Delivery offset")
        _require_count(pagination["limit"], "Delivery limit", minimum=1)
        _require_count(pagination["total_records"], "Delivery total records")
        if type(pagination["has_more"]) is not bool:
            raise MalformedToolResponseError(
                "Delivery has_more must be boolean."
            )
        if (
            summary["total_riders"] != len(partners)
            or summary["total_deliveries"] != pagination["total_records"]
        ):
            raise MalformedToolResponseError(
                "Delivery summary counts do not match the response."
            )

        insights = _validate_record_list(
            result["operational_insights"],
            {"type", "count", "order_numbers"},
            "Operational insight",
        )
        if len(insights) != 3:
            raise MalformedToolResponseError(
                "Delivery overview must contain the three service-generated insights."
            )
        insight_types = set()
        for insight in insights:
            _require_text(insight["type"], "Operational insight type")
            insight_types.add(insight["type"])
            _require_count(insight["count"], "Operational insight count")
            order_numbers = insight["order_numbers"]
            if not isinstance(order_numbers, list):
                raise MalformedToolResponseError(
                    "Operational insight order numbers must be a list."
                )
            for order_number in order_numbers:
                _require_text(order_number, "Operational insight order number")
        if insight_types != {
            "sla_breached",
            "approaching_deadline",
            "unassigned_active",
        }:
            raise MalformedToolResponseError(
                "Delivery overview has unexpected operational insights."
            )
        _validate_fixed_text_list(
            result["data_limitations"],
            2,
            "Delivery data limitation",
        )
        return

    if tool_id == ToolId.RAG_DELIVERY_RECORDS:
        _validate_record_list(data, _DELIVERY_FIELDS, "RAG delivery")
        return

    if tool_id == ToolId.RAG_PARTNER_RECORDS:
        result = _require_mapping(
            data,
            {"partners", "performance"},
            "RAG partner",
        )
        partners = result["partners"]
        performance = result["performance"]
        if allow_partial_partner_data:
            if partners is not None:
                _validate_record_list(partners, _PARTNER_FIELDS, "Partner")
            if performance is not None:
                _validate_record_list(
                    performance,
                    _PARTNER_PERFORMANCE_FIELDS,
                    "Partner performance",
                )
            if partners is None and performance is None:
                raise MalformedToolResponseError(
                    "Partial partner response contains no data."
                )
            return
        _validate_record_list(partners, _PARTNER_FIELDS, "Partner")
        _validate_record_list(
            performance,
            _PARTNER_PERFORMANCE_FIELDS,
            "Partner performance",
        )
        return

    raise MalformedToolResponseError("Tool response has no registered validator.")


class ReadOnlyToolRegistry:
    @property
    def registered_tool_ids(self) -> tuple[ToolId, ...]:
        return tuple(_TOOL_SPECS)

    @property
    def specs(self) -> Mapping[ToolId, ToolSpec]:
        return _TOOL_SPECS

    def execute(
        self,
        tool_id: ToolId | str,
        arguments: Mapping[str, object],
        db: Session,
    ) -> ToolResult:
        try:
            resolved_tool_id = (
                tool_id if isinstance(tool_id, ToolId) else ToolId(tool_id)
            )
        except (TypeError, ValueError) as error:
            raise UnknownToolError(f"Unknown read-only tool: {tool_id!r}.") from error

        spec = _TOOL_SPECS.get(resolved_tool_id)
        if spec is None:
            raise UnknownToolError(
                f"Tool is not registered: '{resolved_tool_id.value}'."
            )

        if not isinstance(arguments, Mapping):
            raise InvalidToolArgumentsError(
                f"Arguments for '{resolved_tool_id.value}' must be an object."
            )

        try:
            validated_arguments = spec.arguments_model.model_validate(
                dict(arguments)
            )
        except ValidationError as error:
            details = "; ".join(
                f"{'.'.join(str(part) for part in item['loc'])}: {item['msg']}"
                for item in error.errors(
                    include_input=False,
                    include_context=False,
                    include_url=False,
                )
            )
            raise InvalidToolArgumentsError(
                f"Invalid arguments for '{resolved_tool_id.value}': {details}"
            ) from error

        status: Literal["ok", "partial", "not_found", "unavailable"] = "ok"
        warnings: list[str] = []
        error_code = None
        allow_partial_partner_data = False

        try:
            raw_data = spec.handler(db, validated_arguments)
            if isinstance(raw_data, PartialToolData):
                partial_data = raw_data
                raw_data = partial_data.data
                status = "partial"
                warnings.extend(partial_data.warnings)
                error_code = partial_data.error_code
                allow_partial_partner_data = True
            data = _JSON_VALUE_ADAPTER.validate_python(
                jsonable_encoder(raw_data)
            )
            _validate_service_response(
                resolved_tool_id,
                data,
                allow_partial_partner_data=allow_partial_partner_data,
            )
        except (MalformedToolResponseError, ValidationError):
            logger.exception(
                "Read-only tool '%s' returned a malformed response.",
                resolved_tool_id.value,
            )
            return ToolResult(
                tool_id=resolved_tool_id,
                status="unavailable",
                error_code="invalid_tool_response",
                warnings=["The tool returned an invalid response."],
            )
        except Exception as error:
            logger.exception(
                "Read-only tool '%s' failed.",
                resolved_tool_id.value,
            )
            return ToolResult(
                tool_id=resolved_tool_id,
                status="unavailable",
                error_code="tool_execution_failed",
            )

        if (
            resolved_tool_id == ToolId.RAG_DELIVERY_RECORDS
            and isinstance(validated_arguments, RagDeliveryRecordsArguments)
            and validated_arguments.order_number is not None
            and not data
        ):
            status = "not_found"

        return ToolResult(
            tool_id=resolved_tool_id,
            status=status,
            data=data,
            warnings=warnings,
            error_code=error_code,
        )

    def execute_many(
        self,
        calls: Iterable[ToolCall],
        db: Session,
    ) -> tuple[ToolResult, ...]:
        results = []
        for call in calls:
            results.append(self.execute(call.tool_id, call.arguments, db))
        return tuple(results)


tool_registry = ReadOnlyToolRegistry()
