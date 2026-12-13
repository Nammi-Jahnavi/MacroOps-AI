from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Iterable
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.session import engine
from app.models.delivery import Delivery
from app.models.delivery_partner import DeliveryPartner
from app.models.exception import ExceptionRecord
from app.models.inventory import Inventory
from app.models.order import Order
from app.models.order_item import OrderItem
from app.models.pick_pack_task import PickPackTask
from app.models.product import Product
from app.models.warehouse import Warehouse


DEFAULT_DATA_DIR = (
    Path(__file__).resolve().parents[1]
    / "generated"
    / "synthetic_operational_v1_seed_20261210"
)

CSV_COLUMNS = {
    "warehouses": ("id", "warehouse_code", "name", "city", "created_at"),
    "products": ("id", "product_code", "name", "category", "created_at"),
    "inventory": (
        "id", "warehouse_id", "product_id", "available_quantity",
        "reserved_quantity", "updated_at",
    ),
    "delivery_partners": (
        "id", "partner_code", "display_name", "availability_status", "created_at",
    ),
    "orders": (
        "id", "order_number", "customer_reference", "warehouse_id",
        "order_status", "created_at", "promised_delivery_at", "updated_at",
    ),
    "order_items": (
        "id", "order_id", "product_id", "quantity", "unit_price",
    ),
    "pick_pack_tasks": (
        "id", "order_id", "task_type", "task_status", "started_at",
        "completed_at", "created_at",
    ),
    "deliveries": (
        "id", "order_id", "delivery_partner_id", "delivery_status",
        "assigned_at", "dispatched_at", "delivered_at", "created_at",
    ),
    "exceptions": (
        "id", "order_id", "delivery_id", "exception_type", "severity",
        "description", "exception_status", "detected_at", "resolved_at",
    ),
}

REQUIRED_FIELDS = {
    "warehouses": ("id", "warehouse_code", "name", "city", "created_at"),
    "products": ("id", "product_code", "name", "category", "created_at"),
    "inventory": (
        "id", "warehouse_id", "product_id", "available_quantity",
        "reserved_quantity", "updated_at",
    ),
    "delivery_partners": (
        "id", "partner_code", "display_name", "availability_status", "created_at",
    ),
    "orders": (
        "id", "order_number", "warehouse_id", "order_status",
        "created_at", "promised_delivery_at", "updated_at",
    ),
    "order_items": ("id", "order_id", "product_id", "quantity", "unit_price"),
    "pick_pack_tasks": (
        "id", "order_id", "task_type", "task_status", "created_at",
    ),
    "deliveries": ("id", "order_id", "delivery_status", "created_at"),
    "exceptions": (
        "id", "order_id", "exception_type", "severity", "description",
        "exception_status", "detected_at",
    ),
}

ORDER_STATUSES = {
    "PLACED", "PENDING", "IN_PROGRESS", "ASSIGNED", "IN_TRANSIT", "DELIVERED",
}
DELIVERY_STATUSES = {"PENDING", "ASSIGNED", "DISPATCHED", "IN_TRANSIT", "DELIVERED"}
TASK_TYPES = {"PICK", "PACK"}
TASK_STATUSES = {"PENDING", "IN_PROGRESS", "COMPLETED"}
PARTNER_STATUSES = {"AVAILABLE", "BUSY", "UNAVAILABLE"}
EXCEPTION_STATUSES = {"OPEN", "IN_PROGRESS", "RESOLVED"}
EXCEPTION_SEVERITIES = {"LOW", "MEDIUM", "HIGH", "CRITICAL"}
EXCEPTION_TYPES = {
    "INVENTORY_DELAY", "TRANSIT_DELAY", "WAREHOUSE_QUEUE",
}


class ImportValidationError(Exception):
    pass


def _parse_datetime(value: str, field: str) -> datetime:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ImportValidationError(f"Invalid timestamp for {field}: {value}") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _parse_uuid(value: str, field: str) -> UUID:
    try:
        return UUID(value)
    except (TypeError, ValueError, AttributeError) as exc:
        raise ImportValidationError(f"Invalid UUID for {field}: {value}") from exc


def _parse_int(value: str, field: str) -> int:
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise ImportValidationError(f"Invalid integer for {field}: {value}") from exc


def _parse_decimal(value: str, field: str) -> Decimal:
    try:
        parsed = Decimal(value)
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ImportValidationError(
            f"Invalid decimal for {field}: {value}"
        ) from exc
    if not parsed.is_finite():
        raise ImportValidationError(f"Invalid decimal for {field}: {value}")
    return parsed


def load_csv_files(data_dir: Path) -> dict[str, list[dict[str, str]]]:
    datasets: dict[str, list[dict[str, str]]] = {}
    for name, expected_columns in CSV_COLUMNS.items():
        path = data_dir / f"{name}.csv"
        if not path.is_file():
            raise ImportValidationError(f"Missing CSV file: {path}")
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            actual = tuple(reader.fieldnames or ())
            if actual != expected_columns:
                raise ImportValidationError(
                    f"Column mismatch in {path.name}: "
                    f"expected {list(expected_columns)}, got {list(actual)}"
                )
            rows = list(reader)
        for index, row in enumerate(rows, start=2):
            missing = [
                field for field in REQUIRED_FIELDS[name]
                if row.get(field) in (None, "")
            ]
            if missing:
                raise ImportValidationError(
                    f"{path.name} row {index} missing: {', '.join(missing)}"
                )
        datasets[name] = rows
    return datasets


def validate_database_name() -> None:
    url = make_url(settings.DATABASE_URL)
    if url.database != "macroops_backend":
        raise ImportValidationError(
            "Refusing to use a database other than macroops_backend "
            "(configured database name was rejected)"
        )


def verify_database_connection(connection: Any) -> None:
    database = connection.exec_driver_sql(
        "SELECT current_database()"
    ).scalar_one()
    if database != "macroops_backend":
        raise ImportValidationError(
            "Refusing to inspect a database other than macroops_backend"
        )


def validate_dataset(
    datasets: dict[str, list[dict[str, str]]],
) -> dict[str, list[dict[str, Any]]]:
    normalized: dict[str, list[dict[str, Any]]] = {}

    for name, rows in datasets.items():
        normalized[name] = []
        for row in rows:
            item = dict(row)
            for field in ("id", "warehouse_id", "product_id", "order_id",
                          "delivery_id", "delivery_partner_id"):
                if field in item and item[field]:
                    item[field] = _parse_uuid(item[field], f"{name}.{field}")
            normalized[name].append(item)

    id_tables = (
        "warehouses", "products", "inventory", "delivery_partners",
        "orders", "order_items", "pick_pack_tasks", "deliveries", "exceptions",
    )
    for table in id_tables:
        ids = [str(row["id"]) for row in normalized[table]]
        duplicates = [value for value, count in Counter(ids).items() if count > 1]
        if duplicates:
            raise ImportValidationError(
                f"Duplicate primary keys in {table}: {duplicates[:5]}"
            )

    business_keys = (
        ("warehouses", "warehouse_code"),
        ("products", "product_code"),
        ("delivery_partners", "partner_code"),
        ("orders", "order_number"),
    )
    for table, field in business_keys:
        values = [row[field] for row in normalized[table]]
        duplicates = [value for value, count in Counter(values).items() if count > 1]
        if duplicates:
            raise ImportValidationError(
                f"Duplicate {field} in {table}: {duplicates[:5]}"
            )

    warehouse_ids = {str(row["id"]) for row in normalized["warehouses"]}
    product_ids = {str(row["id"]) for row in normalized["products"]}
    partner_ids = {str(row["id"]) for row in normalized["delivery_partners"]}
    order_ids = {str(row["id"]) for row in normalized["orders"]}
    delivery_ids = {str(row["id"]) for row in normalized["deliveries"]}

    for row in normalized["warehouses"]:
        row["created_at"] = _parse_datetime(row["created_at"], "warehouses.created_at")
    for row in normalized["products"]:
        row["created_at"] = _parse_datetime(row["created_at"], "products.created_at")
    for row in normalized["delivery_partners"]:
        if row["availability_status"] not in PARTNER_STATUSES:
            raise ImportValidationError(
                f"Invalid partner status: {row['availability_status']}"
            )
        row["created_at"] = _parse_datetime(
            row["created_at"], "delivery_partners.created_at"
        )

    inventory_pairs = set()
    for row in normalized["inventory"]:
        if str(row["warehouse_id"]) not in warehouse_ids:
            raise ImportValidationError("Inventory references unknown warehouse")
        if str(row["product_id"]) not in product_ids:
            raise ImportValidationError("Inventory references unknown product")
        pair = (str(row["warehouse_id"]), str(row["product_id"]))
        if pair in inventory_pairs:
            raise ImportValidationError("Duplicate warehouse/product inventory pair")
        inventory_pairs.add(pair)
        row["available_quantity"] = _parse_int(
            row["available_quantity"], "inventory.available_quantity"
        )
        row["reserved_quantity"] = _parse_int(
            row["reserved_quantity"], "inventory.reserved_quantity"
        )
        if row["available_quantity"] < 0 or row["reserved_quantity"] < 0:
            raise ImportValidationError("Inventory quantities must be nonnegative")
        row["updated_at"] = _parse_datetime(row["updated_at"], "inventory.updated_at")

    orders_by_id = {}
    for row in normalized["orders"]:
        if str(row["warehouse_id"]) not in warehouse_ids:
            raise ImportValidationError("Order references unknown warehouse")
        if row["order_status"] not in ORDER_STATUSES:
            raise ImportValidationError(
                f"Invalid order status: {row['order_status']}"
            )
        row["created_at"] = _parse_datetime(row["created_at"], "orders.created_at")
        row["promised_delivery_at"] = _parse_datetime(
            row["promised_delivery_at"], "orders.promised_delivery_at"
        )
        row["updated_at"] = _parse_datetime(row["updated_at"], "orders.updated_at")
        if not row["created_at"] < row["promised_delivery_at"]:
            raise ImportValidationError(
                f"Promise precedes creation for order {row['order_number']}"
            )
        if not row["created_at"] <= row["updated_at"]:
            raise ImportValidationError(
                f"Invalid order timestamps for {row['order_number']}"
            )
        orders_by_id[str(row["id"])] = row

    for row in normalized["order_items"]:
        if str(row["order_id"]) not in order_ids:
            raise ImportValidationError("Order item references unknown order")
        if str(row["product_id"]) not in product_ids:
            raise ImportValidationError("Order item references unknown product")
        row["quantity"] = _parse_int(row["quantity"], "order_items.quantity")
        row["unit_price"] = _parse_decimal(
            row["unit_price"], "order_items.unit_price"
        )
        if row["quantity"] <= 0:
            raise ImportValidationError("Order item quantity must be positive")
        if row["unit_price"] < 0:
            raise ImportValidationError("Order item price must be nonnegative")

    tasks_by_order: dict[str, set[str]] = defaultdict(set)
    for row in normalized["pick_pack_tasks"]:
        if str(row["order_id"]) not in order_ids:
            raise ImportValidationError("Pick/pack task references unknown order")
        if row["task_type"] not in TASK_TYPES:
            raise ImportValidationError(
                f"Invalid task type: {row['task_type']}"
            )
        if row["task_status"] not in TASK_STATUSES:
            raise ImportValidationError(
                f"Invalid task status: {row['task_status']}"
            )
        if row["task_type"] in tasks_by_order[str(row["order_id"])]:
            raise ImportValidationError(
                f"Duplicate {row['task_type']} task for order {row['order_id']}"
            )
        tasks_by_order[str(row["order_id"])].add(row["task_type"])
        row["created_at"] = _parse_datetime(
            row["created_at"], "pick_pack_tasks.created_at"
        )
        row["started_at"] = (
            _parse_datetime(row["started_at"], "pick_pack_tasks.started_at")
            if row["started_at"] else None
        )
        row["completed_at"] = (
            _parse_datetime(row["completed_at"], "pick_pack_tasks.completed_at")
            if row["completed_at"] else None
        )
        order = orders_by_id[str(row["order_id"])]
        if row["created_at"] < order["created_at"]:
            raise ImportValidationError("Task predates its order")
        if row["started_at"] and row["completed_at"]:
            if not row["created_at"] <= row["started_at"] <= row["completed_at"]:
                raise ImportValidationError("Invalid pick/pack task timestamp order")
        elif row["started_at"]:
            if not row["created_at"] <= row["started_at"]:
                raise ImportValidationError("Invalid task started timestamp")
        if row["task_status"] == "PENDING" and (
            row["started_at"] or row["completed_at"]
        ):
            raise ImportValidationError("PENDING task has task timestamps")
        if row["task_status"] == "IN_PROGRESS" and (
            not row["started_at"] or row["completed_at"]
        ):
            raise ImportValidationError("IN_PROGRESS task has invalid timestamps")
        if row["task_status"] == "COMPLETED" and (
            not row["started_at"] or not row["completed_at"]
        ):
            raise ImportValidationError("COMPLETED task lacks timestamps")

    deliveries_by_order: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in normalized["deliveries"]:
        if str(row["order_id"]) not in order_ids:
            raise ImportValidationError("Delivery references unknown order")
        if (row["delivery_partner_id"]
                and str(row["delivery_partner_id"]) not in partner_ids):
            raise ImportValidationError("Delivery references unknown partner")
        if row["delivery_status"] not in DELIVERY_STATUSES:
            raise ImportValidationError(
                f"Invalid delivery status: {row['delivery_status']}"
            )
        row["created_at"] = _parse_datetime(row["created_at"], "deliveries.created_at")
        row["assigned_at"] = (
            _parse_datetime(row["assigned_at"], "deliveries.assigned_at")
            if row["assigned_at"] else None
        )
        row["dispatched_at"] = (
            _parse_datetime(row["dispatched_at"], "deliveries.dispatched_at")
            if row["dispatched_at"] else None
        )
        row["delivered_at"] = (
            _parse_datetime(row["delivered_at"], "deliveries.delivered_at")
            if row["delivered_at"] else None
        )
        timestamps = [
            value for value in (
                row["assigned_at"], row["dispatched_at"], row["delivered_at"]
            ) if value is not None
        ]
        if timestamps != sorted(timestamps):
            raise ImportValidationError("Invalid delivery timestamp order")
        if row["created_at"] > min(timestamps, default=row["created_at"]):
            raise ImportValidationError("Delivery event predates delivery creation")
        if row["delivery_status"] == "DELIVERED" and not row["delivered_at"]:
            raise ImportValidationError("DELIVERED delivery lacks delivered_at")
        if row["delivery_status"] != "DELIVERED" and row["delivered_at"]:
            raise ImportValidationError("Undelivered status has delivered_at")
        deliveries_by_order[str(row["order_id"])].append(row)
    for order_id, deliveries in deliveries_by_order.items():
        if len(deliveries) != 1:
            raise ImportValidationError(
                f"Order {order_id} has {len(deliveries)} deliveries; expected 1"
            )

    for order_id in order_ids:
        if len(deliveries_by_order[order_id]) != 1:
            raise ImportValidationError(
                f"Order {order_id} is missing exactly one delivery"
            )
        if tasks_by_order[order_id] != TASK_TYPES:
            raise ImportValidationError(
                f"Order {order_id} is missing PICK or PACK task"
            )

    for row in normalized["exceptions"]:
        if str(row["order_id"]) not in order_ids:
            raise ImportValidationError("Exception references unknown order")
        if (row["delivery_id"]
                and str(row["delivery_id"]) not in delivery_ids):
            raise ImportValidationError("Exception references unknown delivery")
        if row["delivery_id"]:
            delivery_matches = [
                delivery
                for delivery in deliveries_by_order.get(
                    str(row["order_id"]), []
                )
                if str(delivery["id"]) == str(row["delivery_id"])
            ]
            if not delivery_matches:
                raise ImportValidationError(
                    "Exception delivery does not belong to the exception order"
                )
        if row["exception_type"] not in EXCEPTION_TYPES:
            raise ImportValidationError(
                f"Invalid exception type: {row['exception_type']}"
            )
        if row["severity"] not in EXCEPTION_SEVERITIES:
            raise ImportValidationError(
                f"Invalid exception severity: {row['severity']}"
            )
        if row["exception_status"] not in EXCEPTION_STATUSES:
            raise ImportValidationError(
                f"Invalid exception status: {row['exception_status']}"
            )
        row["detected_at"] = _parse_datetime(
            row["detected_at"], "exceptions.detected_at"
        )
        row["resolved_at"] = (
            _parse_datetime(row["resolved_at"], "exceptions.resolved_at")
            if row["resolved_at"] else None
        )
        order = orders_by_id[str(row["order_id"])]
        if not order["created_at"] <= row["detected_at"]:
            raise ImportValidationError("Exception detected before its order")
        if row["resolved_at"] and row["resolved_at"] < row["detected_at"]:
            raise ImportValidationError("Exception resolved before it was detected")
        if row["exception_status"] == "RESOLVED" and not row["resolved_at"]:
            raise ImportValidationError("RESOLVED exception lacks resolved_at")
        if row["exception_status"] != "RESOLVED" and row["resolved_at"]:
            raise ImportValidationError("Unresolved exception has resolved_at")

    return normalized


def _fetch_existing(connection: Any) -> dict[str, list[dict[str, Any]]]:
    queries = {
        "warehouses": text(
            "SELECT id, warehouse_code, name, city, created_at FROM warehouses"
        ),
        "products": text(
            "SELECT id, product_code, name, category, created_at FROM products"
        ),
        "inventory": text(
            "SELECT id, warehouse_id, product_id, available_quantity, "
            "reserved_quantity, updated_at FROM inventory"
        ),
        "delivery_partners": text(
            "SELECT id, partner_code, display_name, availability_status, "
            "created_at FROM delivery_partners"
        ),
        "orders": text(
            "SELECT id, order_number, customer_reference, warehouse_id, "
            "order_status, created_at, promised_delivery_at, updated_at FROM orders"
        ),
        "order_items": text(
            "SELECT id, order_id, product_id, quantity, unit_price FROM order_items"
        ),
        "pick_pack_tasks": text(
            "SELECT id, order_id, task_type, task_status, started_at, "
            "completed_at, created_at FROM pick_pack_tasks"
        ),
        "deliveries": text(
            "SELECT id, order_id, delivery_partner_id, delivery_status, "
            "assigned_at, dispatched_at, delivered_at, created_at FROM deliveries"
        ),
        "exceptions": text(
            "SELECT id, order_id, delivery_id, exception_type, severity, "
            "description, exception_status, detected_at, resolved_at FROM exceptions"
        ),
    }
    existing = {}
    for table, statement in queries.items():
        existing[table] = [
            dict(row._mapping) for row in connection.execute(statement)
        ]
    return existing


def _normalize_for_comparison(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)
    if isinstance(value, Decimal):
        return value.normalize()
    if isinstance(value, bytes):
        return value.hex()
    return value


def compare_imported_record(
    table: str,
    existing_row: dict[str, Any],
    generated_row: dict[str, Any],
) -> list[str]:
    mismatches: list[str] = []
    for field in CSV_COLUMNS[table]:
        if field not in existing_row:
            mismatches.append(field)
            continue
        existing_value = _normalize_for_comparison(existing_row[field])
        generated_value = _normalize_for_comparison(generated_row[field])
        if isinstance(generated_value, Decimal) and isinstance(
            existing_value, Decimal
        ):
            if generated_value != existing_value:
                mismatches.append(field)
        elif existing_value != generated_value:
            mismatches.append(field)
    return mismatches


def assess_collisions(
    generated: dict[str, list[dict[str, Any]]],
    existing: dict[str, list[dict[str, Any]]],
) -> tuple[list[str], list[str], str]:
    conflicts: list[str] = []
    partial: list[str] = []

    business_fields = {
        "warehouses": "warehouse_code",
        "products": "product_code",
        "delivery_partners": "partner_code",
        "orders": "order_number",
    }
    missing_count = 0
    existing_count = 0
    table_existing_count: dict[str, int] = Counter()
    table_missing_count: dict[str, int] = Counter()

    for table, rows in generated.items():
        existing_by_id = {
            str(row["id"]): row for row in existing[table]
        }

        for row in rows:
            row_id = str(row["id"])
            existing_row = existing_by_id.get(row_id)

            if table in business_fields:
                field = business_fields[table]
                existing_by_business = {
                    str(item[field]): item for item in existing[table]
                }
                business_value = row[field]
                business_row = existing_by_business.get(business_value)
                if existing_row is None and business_row is None:
                    missing_count += 1
                elif (
                    business_row is not None
                    and str(business_row["id"]) != row_id
                ):
                    conflicts.append(
                        f"{table} natural key conflict for {business_value}"
                    )
                    partial.append(table)

            if table == "inventory":
                pair = (
                    str(row["warehouse_id"]),
                    str(row["product_id"]),
                )
                pair_matches = []
                for item in existing[table]:
                    item_pair = (
                        str(item["warehouse_id"]),
                        str(item["product_id"]),
                    )
                    if item_pair == pair:
                        pair_matches.append(item)
                if not pair_matches:
                    if existing_row is not None:
                        conflicts.append(
                            "inventory PK conflicts with a different natural key"
                        )
                        partial.append(table)
                    else:
                        missing_count += 1
                elif len(pair_matches) == 1:
                    if existing_row is None:
                        conflicts.append(
                            "inventory natural key conflicts with a different ID"
                        )
                        partial.append(table)
                    elif str(pair_matches[0]["id"]) != row_id:
                        conflicts.append(
                            "inventory ID/natural-key conflict"
                        )
                        partial.append(table)
                else:
                    conflicts.append("duplicate inventory natural key in database")
                    partial.append(table)

            if existing_row is None:
                if table not in {"warehouses", "products",
                                 "delivery_partners", "orders", "inventory"}:
                    missing_count += 1
                table_missing_count[table] += 1
                continue

            existing_count += 1
            table_existing_count[table] += 1
            mismatches = compare_imported_record(table, existing_row, row)
            if mismatches:
                conflicts.extend(
                    f"{table} {row_id} field mismatch: {field}"
                    for field in mismatches
                )
                partial.append(table)

    for table in CSV_COLUMNS:
        if table_existing_count[table] and table_missing_count[table]:
            partial.append(table)

    if conflicts:
        classification = "PARTIAL_OR_CONFLICTING"
    elif missing_count == sum(len(rows) for rows in generated.values()):
        classification = "FRESH"
    elif existing_count == sum(len(rows) for rows in generated.values()):
        classification = "COMPLETE_MATCH"
    else:
        classification = "PARTIAL_OR_CONFLICTING"

    return conflicts, list(dict.fromkeys(partial)), classification


def insert_dataset(connection: Any, generated: dict[str, list[dict[str, Any]]]) -> None:
    with Session(bind=connection) as session:
        for row in generated["warehouses"]:
            session.add(Warehouse(
                id=row["id"], warehouse_code=row["warehouse_code"],
                name=row["name"], city=row["city"], created_at=row["created_at"],
            ))
        for row in generated["products"]:
            session.add(Product(
                id=row["id"], product_code=row["product_code"],
                name=row["name"], category=row["category"],
                created_at=row["created_at"],
            ))
        session.flush()

        for row in generated["inventory"]:
            session.add(Inventory(
                id=row["id"], warehouse_id=row["warehouse_id"],
                product_id=row["product_id"],
                available_quantity=row["available_quantity"],
                reserved_quantity=row["reserved_quantity"],
                updated_at=row["updated_at"],
            ))
        for row in generated["delivery_partners"]:
            session.add(DeliveryPartner(
                id=row["id"], partner_code=row["partner_code"],
                display_name=row["display_name"],
                availability_status=row["availability_status"],
                created_at=row["created_at"],
            ))
        session.flush()

        for row in generated["orders"]:
            session.add(Order(
                id=row["id"], order_number=row["order_number"],
                customer_reference=row.get("customer_reference") or None,
                warehouse_id=row["warehouse_id"],
                order_status=row["order_status"],
                created_at=row["created_at"],
                promised_delivery_at=row["promised_delivery_at"],
                updated_at=row["updated_at"],
            ))
        session.flush()

        for row in generated["order_items"]:
            session.add(OrderItem(
                id=row["id"], order_id=row["order_id"],
                product_id=row["product_id"], quantity=row["quantity"],
                unit_price=row["unit_price"],
            ))
        for row in generated["pick_pack_tasks"]:
            session.add(PickPackTask(
                id=row["id"], order_id=row["order_id"],
                task_type=row["task_type"], task_status=row["task_status"],
                started_at=row["started_at"], completed_at=row["completed_at"],
                created_at=row["created_at"],
            ))
        for row in generated["deliveries"]:
            session.add(Delivery(
                id=row["id"], order_id=row["order_id"],
                delivery_partner_id=row["delivery_partner_id"] or None,
                delivery_status=row["delivery_status"],
                assigned_at=row["assigned_at"], dispatched_at=row["dispatched_at"],
                delivered_at=row["delivered_at"], created_at=row["created_at"],
            ))
        for row in generated["exceptions"]:
            session.add(ExceptionRecord(
                id=row["id"], order_id=row["order_id"],
                delivery_id=row["delivery_id"] or None,
                exception_type=row["exception_type"], severity=row["severity"],
                description=row["description"],
                exception_status=row["exception_status"],
                detected_at=row["detected_at"], resolved_at=row["resolved_at"],
            ))
        session.flush()


def run_import(data_dir: Path, apply: bool) -> dict[str, Any]:
    validate_database_name()
    csv_data = load_csv_files(data_dir)
    generated = validate_dataset(csv_data)

    counts = {table: len(rows) for table, rows in generated.items()}
    report: dict[str, Any] = {
        "mode": "apply" if apply else "dry-run",
        "database": "macroops_backend",
        "dataset": str(data_dir),
        "record_counts": counts,
        "writes_performed": False,
    }

    if apply:
        with engine.begin() as connection:
            verify_database_connection(connection)
            existing = _fetch_existing(connection)
            conflicts, partial, classification = assess_collisions(
                generated, existing
            )
            if conflicts:
                raise ImportValidationError(
                    "Conflicting ID or business key; aborting: "
                    + "; ".join(conflicts[:10])
                )
            if partial:
                raise ImportValidationError(
                    "Partial import detected; refusing to continue: "
                    + ", ".join(partial)
                )
            if classification == "COMPLETE_MATCH":
                report["result"] = "already-imported"
                return report
            if classification != "FRESH":
                raise ImportValidationError(
                    f"Dataset classification is {classification}; aborting"
                )
            insert_dataset(connection, generated)
            report["writes_performed"] = True
            report["result"] = "imported"
    else:
        with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
            connection.exec_driver_sql("BEGIN READ ONLY")
            try:
                verify_database_connection(connection)
                existing = _fetch_existing(connection)
                conflicts, partial, classification = assess_collisions(
                    generated, existing
                )
                if conflicts:
                    raise ImportValidationError(
                        "Conflicting ID or business key; aborting: "
                        + "; ".join(conflicts[:10])
                    )
                if partial:
                    raise ImportValidationError(
                        "Partial import detected; refusing to continue: "
                        + ", ".join(partial)
                    )
                if classification not in {"FRESH", "COMPLETE_MATCH"}:
                    raise ImportValidationError(
                        f"Dataset classification is {classification}; aborting"
                    )
                report["result"] = (
                    "already-imported"
                    if classification == "COMPLETE_MATCH"
                    else "ready-to-import"
                )
            finally:
                connection.exec_driver_sql("ROLLBACK")

    return report


def parse_args(argv: Iterable[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Safely validate synthetic operational CSVs for import"
    )
    parser.add_argument(
        "--dataset",
        type=Path,
        default=DEFAULT_DATA_DIR,
        help="Synthetic dataset directory",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Apply inserts; omitted by default, so execution is a dry-run",
    )
    return parser.parse_args(argv)


def main(argv: Iterable[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        report = run_import(args.dataset, args.apply)
    except (ImportValidationError, SQLAlchemyError) as exc:
        print(json.dumps({"mode": "apply" if args.apply else "dry-run", "error": str(exc)}))
        return 1
    print(json.dumps(report, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
