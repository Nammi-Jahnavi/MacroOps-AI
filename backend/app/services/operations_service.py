from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.inventory import Inventory
from app.models.order import Order
from app.models.pick_pack_task import PickPackTask
from app.models.product import Product
from app.models.warehouse import Warehouse


def _utc_date(value: datetime | None):
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).date()


def get_operations_overview(
    db: Session,
    now: datetime | None = None,
) -> dict:
    current_time = now or datetime.now(timezone.utc)
    current_date = _utc_date(current_time)
    first_activity_date = current_date - timedelta(days=6)

    warehouse_rows = db.execute(
        select(Warehouse).order_by(Warehouse.warehouse_code.asc())
    ).scalars().all()
    warehouse_activity: dict[object, dict] = {}
    for warehouse in warehouse_rows:
        warehouse_activity[warehouse.id] = {
            "warehouse_code": warehouse.warehouse_code,
            "warehouse_name": warehouse.name,
            "city": warehouse.city,
            "order_count": 0,
            "task_count": 0,
            "open_task_count": 0,
            "task_status_counts": {},
            "inventory_records": 0,
            "available_units": 0,
            "reserved_units": 0,
            "zero_available_records": 0,
        }
    warehouse_ids_by_code = {
        warehouse.warehouse_code: warehouse.id
        for warehouse in warehouse_rows
    }

    order_status_counts: Counter[str] = Counter()
    daily_orders: Counter[str] = Counter()
    for row in db.execute(
        select(
            Order.order_status,
            Order.warehouse_id,
            Order.created_at,
        )
    ).all():
        status = row.order_status or "UNKNOWN"
        order_status_counts[status] += 1
        warehouse = warehouse_activity.get(row.warehouse_id)
        if warehouse is not None:
            warehouse["order_count"] += 1
        created_date = _utc_date(row.created_at)
        if (
            created_date is not None
            and first_activity_date <= created_date <= current_date
        ):
            daily_orders[created_date.isoformat()] += 1

    task_status_counts: dict[str, Counter[str]] = defaultdict(Counter)
    daily_tasks: Counter[str] = Counter()
    pending_tasks = 0
    in_progress_tasks = 0
    completed_tasks = 0
    for row in db.execute(
        select(
            PickPackTask.task_type,
            PickPackTask.task_status,
            PickPackTask.created_at,
            Order.warehouse_id.label("warehouse_id"),
        )
        .join(Order, PickPackTask.order_id == Order.id)
    ).all():
        task_type = (row.task_type or "UNKNOWN").upper()
        task_status = (row.task_status or "UNKNOWN").upper()
        task_status_counts[task_type][task_status] += 1

        warehouse = warehouse_activity.get(row.warehouse_id)
        if warehouse is not None:
            warehouse["task_count"] += 1
            by_type = warehouse["task_status_counts"].setdefault(
                task_type,
                Counter(),
            )
            by_type[task_status] += 1

        if task_status == "PENDING":
            pending_tasks += 1
        elif task_status == "IN_PROGRESS":
            in_progress_tasks += 1
        elif task_status == "COMPLETED":
            completed_tasks += 1

        if warehouse is not None and task_status in {"PENDING", "IN_PROGRESS"}:
            warehouse["open_task_count"] += 1

        created_date = _utc_date(row.created_at)
        if (
            created_date is not None
            and first_activity_date <= created_date <= current_date
        ):
            daily_tasks[created_date.isoformat()] += 1

    inventory_rows = db.execute(
        select(
            Warehouse.warehouse_code.label("warehouse_code"),
            Warehouse.name.label("warehouse_name"),
            Product.product_code.label("product_code"),
            Product.name.label("product_name"),
            Inventory.available_quantity.label("available_quantity"),
            Inventory.reserved_quantity.label("reserved_quantity"),
            Inventory.updated_at.label("updated_at"),
        )
        .join(Warehouse, Inventory.warehouse_id == Warehouse.id)
        .join(Product, Inventory.product_id == Product.id)
        .order_by(
            Inventory.available_quantity.asc(),
            Warehouse.warehouse_code.asc(),
            Product.product_code.asc(),
        )
    ).all()

    available_units = 0
    reserved_units = 0
    zero_available_inventory = []
    for row in inventory_rows:
        available_units += row.available_quantity
        reserved_units += row.reserved_quantity
        warehouse_id = warehouse_ids_by_code.get(row.warehouse_code)
        if warehouse_id is not None:
            warehouse_summary = warehouse_activity[warehouse_id]
            warehouse_summary["inventory_records"] += 1
            warehouse_summary["available_units"] += row.available_quantity
            warehouse_summary["reserved_units"] += row.reserved_quantity
            if row.available_quantity == 0:
                warehouse_summary["zero_available_records"] += 1

        if row.available_quantity == 0:
            zero_available_inventory.append({
                "warehouse_code": row.warehouse_code,
                "warehouse_name": row.warehouse_name,
                "product_code": row.product_code,
                "product_name": row.product_name,
                "available_quantity": row.available_quantity,
                "reserved_quantity": row.reserved_quantity,
                "updated_at": (
                    row.updated_at.isoformat()
                    if row.updated_at
                    else None
                ),
            })

    for warehouse in warehouse_activity.values():
        warehouse["task_status_counts"] = {
            task_type: dict(sorted(statuses.items()))
            for task_type, statuses in sorted(
                warehouse["task_status_counts"].items()
            )
        }

    pick_pack_progress = [
        {
            "task_type": task_type,
            "total": sum(statuses.values()),
            "status_counts": dict(sorted(statuses.items())),
        }
        for task_type, statuses in sorted(task_status_counts.items())
    ]
    open_tasks_by_warehouse = sorted(
        (
            {
                "warehouse_code": warehouse["warehouse_code"],
                "warehouse_name": warehouse["warehouse_name"],
                "open_task_count": warehouse["open_task_count"],
            }
            for warehouse in warehouse_activity.values()
            if warehouse["open_task_count"] > 0
        ),
        key=lambda item: (-item["open_task_count"], item["warehouse_code"]),
    )

    activity_days = [
        first_activity_date + timedelta(days=day)
        for day in range(7)
    ]

    return {
        "generated_at": current_time.isoformat(),
        "order_status_distribution": [
            {"status": status, "count": count}
            for status, count in sorted(order_status_counts.items())
        ],
        "warehouses": list(warehouse_activity.values()),
        "pick_pack_progress": pick_pack_progress,
        "fulfillment_workload": {
            "total_tasks": sum(sum(statuses.values()) for statuses in task_status_counts.values()),
            "pending_tasks": pending_tasks,
            "in_progress_tasks": in_progress_tasks,
            "completed_tasks": completed_tasks,
            "open_tasks_by_warehouse": open_tasks_by_warehouse,
        },
        "inventory_summary": {
            "inventory_records": len(inventory_rows),
            "available_units": available_units,
            "reserved_units": reserved_units,
            "zero_available_records": len(zero_available_inventory),
            "shortage_signal": (
                "Only records with zero available quantity are flagged; "
                "no reorder threshold is recorded."
            ),
        },
        "zero_available_inventory": zero_available_inventory,
        "daily_activity": [
            {
                "date": day.isoformat(),
                "orders_created": daily_orders[day.isoformat()],
                "tasks_created": daily_tasks[day.isoformat()],
            }
            for day in activity_days
        ],
        "data_limitations": [
            "Warehouse workload is grouped from orders and pick/pack tasks linked to each warehouse.",
            "Daily activity counts record creation dates, not status transitions.",
            "No reorder threshold, stockout cause, or fulfillment cause is recorded.",
        ],
    }
