from __future__ import annotations

import argparse
import csv
import heapq
import json
import os
import random
import shutil
import tempfile
from bisect import bisect_right
from collections import Counter, defaultdict, deque
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from uuid import NAMESPACE_URL, uuid5


SEED = 20261210
ORDER_COUNT = 5_000
AS_OF = datetime(2026, 12, 10, tzinfo=timezone.utc)
WINDOW_START = datetime(2025, 6, 10, tzinfo=timezone.utc)
DEFAULT_OUTPUT = (
    Path(__file__).resolve().parents[1]
    / "generated"
    / "synthetic_operational_v1_seed_20261210"
)

WAREHOUSE_DATA = (
    ("SYN-WH-001", "North Hub", "Delhi"),
    ("SYN-WH-002", "West Hub", "Mumbai"),
    ("SYN-WH-003", "South Hub", "Bengaluru"),
    ("SYN-WH-004", "East Hub", "Kolkata"),
    ("SYN-WH-005", "Central Hub", "Hyderabad"),
)
PRODUCT_CATEGORIES = {
    "Electronics": (1_500, 35_000),
    "Home": (400, 12_000),
    "Apparel": (250, 8_000),
    "Health": (150, 5_000),
    "Sports": (300, 10_000),
}
PRODUCT_NAMES = {
    "Electronics": ("Headphones", "Smart Speaker", "Power Bank", "Webcam"),
    "Home": ("Desk Lamp", "Storage Basket", "Water Bottle", "Bed Linen"),
    "Apparel": ("Cotton Shirt", "Travel Jacket", "Running Socks", "Backpack"),
    "Health": ("Fitness Band", "First Aid Kit", "Foam Roller", "Thermometer"),
    "Sports": ("Yoga Mat", "Training Ball", "Cycling Gloves", "Jump Rope"),
}
PARTNER_STATES = ("AVAILABLE", "BUSY", "UNAVAILABLE")
ORDER_STATUSES = frozenset({
    "PLACED", "PENDING", "IN_PROGRESS", "ASSIGNED", "IN_TRANSIT", "DELIVERED",
})
DELIVERY_STATUSES = frozenset({
    "PENDING", "ASSIGNED", "DISPATCHED", "IN_TRANSIT", "DELIVERED",
})
PARTNER_STATE_WEIGHTS = (0.70, 0.22, 0.08)
SLA_HOURS = (24, 36, 48, 72)
SLA_WEIGHTS = (0.05, 0.10, 0.30, 0.55)

CSV_COLUMNS: dict[str, tuple[str, ...]] = {
    "warehouses": (
        "id", "warehouse_code", "name", "city", "created_at",
    ),
    "products": (
        "id", "product_code", "name", "category", "created_at",
    ),
    "inventory": (
        "id", "warehouse_id", "product_id", "available_quantity",
        "reserved_quantity", "updated_at",
    ),
    "delivery_partners": (
        "id", "partner_code", "display_name", "availability_status",
        "created_at",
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
    "feature_snapshots": (
        "order_id", "warehouse_id", "prediction_at",
        "simulated_candidate_partner_id", "simulated_order_age_hours",
        "simulated_promised_lead_hours", "simulated_item_count",
        "simulated_total_units", "simulated_pick_duration_minutes",
        "simulated_pack_duration_minutes",
        "simulated_inventory_available_units",
        "simulated_inventory_reserved_units",
        "simulated_inventory_stockout_products",
        "simulated_warehouse_open_orders",
        "simulated_partner_availability",
        "simulated_estimated_distance_km", "simulated_hour_of_day",
        "simulated_weekday",
    ),
    "sla_labels": (
        "order_id", "promised_delivery_at", "delivered_at",
        "delivery_status_at_cutoff", "label_status",
        "target_sla_breach", "label_reason", "as_of_utc",
    ),
}

REQUIRED_FIELDS: dict[str, tuple[str, ...]] = {
    "warehouses": ("id", "warehouse_code", "name", "city", "created_at"),
    "products": ("id", "product_code", "name", "category", "created_at"),
    "inventory": (
        "id", "warehouse_id", "product_id", "available_quantity",
        "reserved_quantity", "updated_at",
    ),
    "delivery_partners": (
        "id", "partner_code", "display_name", "availability_status",
        "created_at",
    ),
    "orders": (
        "id", "order_number", "warehouse_id", "order_status", "created_at",
        "promised_delivery_at", "updated_at",
    ),
    "order_items": ("id", "order_id", "product_id", "quantity", "unit_price"),
    "pick_pack_tasks": (
        "id", "order_id", "task_type", "task_status", "created_at",
    ),
    "deliveries": (
        "id", "order_id", "delivery_status", "created_at",
    ),
    "exceptions": (
        "id", "order_id", "exception_type", "severity", "description",
        "exception_status", "detected_at",
    ),
    "feature_snapshots": (
        "order_id", "warehouse_id", "prediction_at",
        "simulated_candidate_partner_id", "simulated_order_age_hours",
        "simulated_promised_lead_hours", "simulated_item_count",
        "simulated_total_units", "simulated_pick_duration_minutes",
        "simulated_pack_duration_minutes",
        "simulated_inventory_available_units",
        "simulated_inventory_reserved_units",
        "simulated_inventory_stockout_products",
        "simulated_warehouse_open_orders",
        "simulated_partner_availability",
        "simulated_estimated_distance_km", "simulated_hour_of_day",
        "simulated_weekday",
    ),
    "sla_labels": (
        "order_id", "promised_delivery_at", "delivery_status_at_cutoff",
        "label_status", "label_reason", "as_of_utc",
    ),
}

FEATURE_PROVENANCE = {
    "simulated_order_age_hours": (
        "Derived from generated order and prediction timestamps."
    ),
    "simulated_promised_lead_hours": (
        "Derived from the generated promise timestamp, known at prediction time."
    ),
    "simulated_item_count": "Derived from generated order-item rows.",
    "simulated_total_units": "Derived from generated order-item quantities.",
    "simulated_pick_duration_minutes": (
        "Derived from generated pick-task timestamps completed before prediction."
    ),
    "simulated_pack_duration_minutes": (
        "Derived from generated pack-task timestamps completed at prediction."
    ),
    "simulated_inventory_available_units": (
        "Simulated inventory state reconstructed from synthetic stock events."
    ),
    "simulated_inventory_reserved_units": (
        "Simulated inventory reservations as of the prediction timestamp."
    ),
    "simulated_inventory_stockout_products": (
        "Count of synthetic product lines that required simulated replenishment."
    ),
    "simulated_warehouse_open_orders": (
        "Synthetic orders created but not yet pack-complete at prediction time."
    ),
    "simulated_partner_availability": (
        "Simulated partner state at candidate selection; not observed history."
    ),
    "simulated_estimated_distance_km": (
        "Simulated route estimate; not a real address, route, or measurement."
    ),
    "simulated_hour_of_day": "Derived from the generated prediction timestamp.",
    "simulated_weekday": "Derived from the generated prediction timestamp.",
}


def _id(seed: int, entity: str, key: str) -> str:
    return str(uuid5(
        NAMESPACE_URL,
        f"macroops-ai:synthetic-operational-v1:{seed}:{entity}:{key}",
    ))


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    return value.astimezone(timezone.utc).isoformat(timespec="seconds").replace(
        "+00:00", "Z"
    )


def _parse(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _uniform_time(
    rng: random.Random,
    start: datetime,
    end: datetime,
) -> datetime:
    seconds = (end - start).total_seconds()
    return start + timedelta(seconds=rng.random() * seconds)


def _task_row(
    seed: int,
    order_number: str,
    task_type: str,
    created_at: datetime,
    started_at: datetime,
    completed_at: datetime,
) -> dict[str, Any]:
    started_visible = started_at if started_at <= AS_OF else None
    completed_visible = completed_at if completed_at <= AS_OF else None
    if completed_visible is not None:
        status = "COMPLETED"
    elif started_visible is not None:
        status = "IN_PROGRESS"
    else:
        status = "PENDING"
    return {
        "id": _id(seed, "pick-pack-task", f"{order_number}:{task_type}"),
        "order_id": _id(seed, "order", order_number),
        "task_type": task_type,
        "task_status": status,
        "started_at": _iso(started_visible),
        "completed_at": _iso(completed_visible),
        "created_at": _iso(created_at),
    }


def _static_entities(
    seed: int,
    rng: random.Random,
) -> tuple[
    list[dict[str, Any]],
    list[dict[str, Any]],
    list[dict[str, Any]],
    list[dict[str, Any]],
    dict[str, int],
]:
    created_at = WINDOW_START - timedelta(days=30)
    warehouses = [
        {
            "id": _id(seed, "warehouse", code),
            "warehouse_code": code,
            "name": name,
            "city": city,
            "created_at": _iso(created_at),
        }
        for code, name, city in WAREHOUSE_DATA
    ]
    products: list[dict[str, Any]] = []
    for index in range(1, 101):
        category = tuple(PRODUCT_CATEGORIES)[(index - 1) % len(PRODUCT_CATEGORIES)]
        names = PRODUCT_NAMES[category]
        products.append({
            "id": _id(seed, "product", f"SYN-SKU-{index:04d}"),
            "product_code": f"SYN-SKU-{index:04d}",
            "name": f"{names[(index - 1) % len(names)]} {index:03d}",
            "category": category,
            "created_at": _iso(created_at),
        })

    partners = []
    for index in range(1, 26):
        partners.append({
            "id": _id(seed, "delivery-partner", f"SYN-DP-{index:03d}"),
            "partner_code": f"SYN-DP-{index:03d}",
            "display_name": f"Synthetic Delivery Partner {index:02d}",
            "availability_status": rng.choices(
                PARTNER_STATES, weights=PARTNER_STATE_WEIGHTS, k=1
            )[0],
            "created_at": _iso(created_at),
        })

    initial_inventory: dict[str, int] = {}
    inventory = []
    for warehouse in warehouses:
        for product in products:
            key = f"{warehouse['id']}:{product['id']}"
            initial_quantity = rng.randint(35, 120)
            initial_inventory[key] = initial_quantity
            inventory.append({
                "id": _id(seed, "inventory", key),
                "warehouse_id": warehouse["id"],
                "product_id": product["id"],
                "available_quantity": initial_quantity,
                "reserved_quantity": 0,
                "updated_at": _iso(AS_OF),
            })
    return warehouses, products, partners, inventory, initial_inventory


def _build_workload_snapshots(
    snapshots: list[dict[str, Any]],
    states: list[dict[str, Any]],
) -> None:
    events_by_warehouse: dict[str, list[tuple[datetime, int]]] = defaultdict(list)
    snapshots_by_warehouse: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for state in states:
        events_by_warehouse[state["warehouse_id"]].append(
            (state["created_at"], 1)
        )
        events_by_warehouse[state["warehouse_id"]].append(
            (state["pack_completed_at"], -1)
        )
    for snapshot in snapshots:
        snapshots_by_warehouse[snapshot["warehouse_id"]].append(snapshot)

    for warehouse_id, warehouse_snapshots in snapshots_by_warehouse.items():
        events = sorted(events_by_warehouse[warehouse_id])
        warehouse_snapshots.sort(key=lambda row: row["_prediction_at"])
        event_index = 0
        active_orders = 0
        for snapshot in warehouse_snapshots:
            prediction_at = snapshot["_prediction_at"]
            while (
                event_index < len(events)
                and events[event_index][0] <= prediction_at
            ):
                active_orders += events[event_index][1]
                event_index += 1
            snapshot["simulated_warehouse_open_orders"] = max(
                0, active_orders
            )


def _inventory_history(
    initial_inventory: dict[str, int],
    inventory_events: dict[str, list[tuple[datetime, int, int]]],
) -> dict[str, tuple[list[datetime], list[int], list[int]]]:
    history = {}
    for key, initial_available in initial_inventory.items():
        events = sorted(inventory_events.get(key, []), key=lambda row: row[0])
        times: list[datetime] = []
        available_values: list[int] = []
        reserved_values: list[int] = []
        available = initial_available
        reserved = 0
        for event_at, available_delta, reserved_delta in events:
            available += available_delta
            reserved += reserved_delta
            if available < 0 or reserved < 0:
                raise ValueError(f"Invalid simulated inventory history for {key}")
            times.append(event_at)
            available_values.append(available)
            reserved_values.append(reserved)
        history[key] = (times, available_values, reserved_values)
    return history


def _inventory_at(
    key: str,
    when: datetime,
    initial_inventory: dict[str, int],
    history: dict[str, tuple[list[datetime], list[int], list[int]]],
) -> tuple[int, int]:
    times, available_values, reserved_values = history[key]
    event_index = bisect_right(times, when) - 1
    if event_index < 0:
        return initial_inventory[key], 0
    return available_values[event_index], reserved_values[event_index]


def _label_for(
    delivered_at: datetime | None,
    promised_at: datetime,
) -> tuple[str, int | None, str]:
    if delivered_at is not None:
        if delivered_at <= promised_at:
            return "LABELED", 0, "DELIVERED_ON_OR_BEFORE_PROMISE"
        return "LABELED", 1, "DELIVERED_AFTER_PROMISE"
    if promised_at <= AS_OF:
        return "LABELED", 1, "PROMISE_PASSED_UNDELIVERED_AT_CUTOFF"
    return "CENSORED", None, "PROMISE_NOT_YET_DUE_AT_CUTOFF"


def generate_dataset(
    seed: int = SEED,
    order_count: int = ORDER_COUNT,
) -> dict[str, list[dict[str, Any]]]:
    if seed < 0:
        raise ValueError("seed must be nonnegative")
    if order_count < 1:
        raise ValueError("order_count must be positive")

    rng = random.Random(seed)
    warehouses, products, partners, inventory, initial_inventory = (
        _static_entities(seed, rng)
    )
    warehouse_ids = [row["id"] for row in warehouses]
    inventory_state = {
        key: {"available": value, "reserved": 0}
        for key, value in initial_inventory.items()
    }
    inventory_events: dict[
        str, list[tuple[datetime, int, int]]
    ] = defaultdict(list)
    restock_heap: list[tuple[datetime, str, int, int]] = []
    recent_orders_by_warehouse: dict[str, deque[datetime]] = defaultdict(deque)

    early_end = AS_OF - timedelta(days=18)
    recent_count = max(1, round(order_count * 0.10))
    plans = []
    for index in range(1, order_count + 1):
        if index > order_count - recent_count:
            created_at = _uniform_time(
                rng, AS_OF - timedelta(days=18), AS_OF
            )
        else:
            created_at = _uniform_time(rng, WINDOW_START, early_end)
        warehouse_id = rng.choice(warehouse_ids)
        chosen_products = rng.sample(products, rng.choices(
            (1, 2, 3, 4, 5),
            weights=(0.12, 0.27, 0.31, 0.20, 0.10),
            k=1,
        )[0])
        item_rows = []
        for item_index, product in enumerate(chosen_products, start=1):
            low_price, high_price = PRODUCT_CATEGORIES[product["category"]]
            unit_price = rng.randint(low_price, high_price)
            item_rows.append({
                "id": _id(
                    seed, "order-item", f"SYN-ORD-{index:06d}:{item_index}"
                ),
                "order_id": _id(seed, "order", f"SYN-ORD-{index:06d}"),
                "product_id": product["id"],
                "quantity": rng.randint(1, 4),
                "unit_price": f"{unit_price:.2f}",
            })
        plans.append({
            "index": index,
            "order_number": f"SYN-ORD-{index:06d}",
            "created_at": created_at,
            "warehouse_id": warehouse_id,
            "items": item_rows,
            "sla_hours": rng.choices(SLA_HOURS, weights=SLA_WEIGHTS, k=1)[0],
        })
    plans.sort(key=lambda row: (row["created_at"], row["order_number"]))

    orders: list[dict[str, Any]] = []
    order_items: list[dict[str, Any]] = []
    tasks: list[dict[str, Any]] = []
    deliveries: list[dict[str, Any]] = []
    exceptions: list[dict[str, Any]] = []
    labels: list[dict[str, Any]] = []
    states: list[dict[str, Any]] = []
    snapshot_internal: list[dict[str, Any]] = []

    for plan in plans:
        created_at = plan["created_at"]
        warehouse_id = plan["warehouse_id"]
        order_number = plan["order_number"]
        order_id = _id(seed, "order", order_number)
        delivery_id = _id(seed, "delivery", order_number)
        order_items.extend(plan["items"])

        while restock_heap and restock_heap[0][0] <= created_at:
            restock_at, stock_key, available_delta, reserved_delta = (
                heapq.heappop(restock_heap)
            )
            stock = inventory_state[stock_key]
            stock["available"] += available_delta
            stock["reserved"] += reserved_delta

        recent_orders = recent_orders_by_warehouse[warehouse_id]
        while recent_orders and recent_orders[0] < created_at - timedelta(hours=24):
            recent_orders.popleft()
        warehouse_load_at_order = len(recent_orders)
        recent_orders.append(created_at)

        inventory_available_at_order = 0
        stockout_products = 0
        inventory_wait_hours = 0.0
        units_total = sum(item["quantity"] for item in plan["items"])
        for item in plan["items"]:
            stock_key = f"{warehouse_id}:{item['product_id']}"
            stock = inventory_state[stock_key]
            available_before = stock["available"]
            inventory_available_at_order += available_before
            quantity = item["quantity"]
            if available_before >= quantity:
                stock["available"] -= quantity
                stock["reserved"] += quantity
                inventory_events[stock_key].append(
                    (created_at, -quantity, quantity)
                )
            else:
                stockout_products += 1
                if available_before:
                    inventory_events[stock_key].append(
                        (created_at, -available_before, 0)
                    )
                missing_units = quantity - available_before
                stock["available"] = 0
                wait_hours = rng.uniform(3.0, 12.0) + missing_units * 0.8
                inventory_wait_hours += wait_hours
                restock_at = created_at + timedelta(hours=wait_hours)
                refill_units = missing_units + rng.randint(8, 30)
                available_delta = refill_units - quantity
                heap_item = (
                    restock_at, stock_key, available_delta, quantity
                )
                heapq.heappush(restock_heap, heap_item)
                inventory_events[stock_key].append(
                    (restock_at, available_delta, quantity)
                )

        item_count = len(plan["items"])
        queue_hours = (
            rng.uniform(0.25, 3.5)
            + min(warehouse_load_at_order, 40) * 0.04
        )
        pick_hours = (
            0.35 + units_total * 0.18 + rng.uniform(0.15, 1.3)
            + min(warehouse_load_at_order, 40) * 0.025
        )
        pack_hours = 0.25 + units_total * 0.10 + rng.uniform(0.1, 0.8)
        pick_started_at = created_at + timedelta(
            hours=queue_hours + inventory_wait_hours
        )
        pick_completed_at = pick_started_at + timedelta(hours=pick_hours)
        pack_started_at = pick_completed_at + timedelta(
            hours=rng.uniform(0.1, 1.5)
        )
        pack_completed_at = pack_started_at + timedelta(hours=pack_hours)

        candidate_partner = rng.choice(partners)
        partner_state = rng.choices(
            PARTNER_STATES, weights=PARTNER_STATE_WEIGHTS, k=1
        )[0]
        if partner_state == "AVAILABLE":
            assignment_wait = rng.uniform(0.25, 2.0)
        elif partner_state == "BUSY":
            assignment_wait = rng.uniform(2.0, 8.0)
        else:
            assignment_wait = rng.uniform(8.0, 20.0)
        assigned_at = pack_completed_at + timedelta(hours=assignment_wait)
        dispatch_delay = rng.uniform(0.25, 2.5)
        dispatched_at = assigned_at + timedelta(hours=dispatch_delay)
        estimated_distance_km = round(rng.uniform(8.0, 420.0), 1)
        transit_hours = (
            12.0 + estimated_distance_km / 28.0
            + rng.uniform(4.0, 18.0)
            + rng.gammavariate(2.0, 2.2)
        )
        actual_delivered_at = dispatched_at + timedelta(hours=transit_hours)
        promised_at = created_at + timedelta(hours=plan["sla_hours"])

        delivered_visible = (
            actual_delivered_at if actual_delivered_at <= AS_OF else None
        )
        assigned_visible = assigned_at if assigned_at <= AS_OF else None
        dispatched_visible = dispatched_at if dispatched_at <= AS_OF else None
        if delivered_visible is not None:
            delivery_status = "DELIVERED"
        elif dispatched_visible is not None:
            delivery_status = "IN_TRANSIT"
        elif assigned_visible is not None:
            delivery_status = "ASSIGNED"
        else:
            delivery_status = "PENDING"

        if delivered_visible is not None:
            order_status = "DELIVERED"
        elif dispatched_visible is not None:
            order_status = "IN_TRANSIT"
        elif assigned_visible is not None:
            order_status = "IN_PROGRESS"
        elif pick_started_at <= AS_OF:
            order_status = "IN_PROGRESS"
        else:
            order_status = "PLACED"
        known_events = [
            created_at,
            *(
                event_at for event_at in (
                    pick_started_at, pick_completed_at, pack_started_at,
                    pack_completed_at, assigned_at, dispatched_at,
                    delivered_visible,
                )
                if event_at is not None and event_at <= AS_OF
            ),
        ]
        updated_at = max(known_events)
        order = {
            "id": order_id,
            "order_number": order_number,
            "customer_reference": f"SYN-CUST-{plan['index']:06d}",
            "warehouse_id": warehouse_id,
            "order_status": order_status,
            "created_at": _iso(created_at),
            "promised_delivery_at": _iso(promised_at),
            "updated_at": _iso(updated_at),
        }
        orders.append(order)
        tasks.append(_task_row(
            seed, order_number, "PICK", created_at,
            pick_started_at, pick_completed_at,
        ))
        tasks.append(_task_row(
            seed, order_number, "PACK", created_at,
            pack_started_at, pack_completed_at,
        ))
        deliveries.append({
            "id": delivery_id,
            "order_id": order_id,
            "delivery_partner_id": (
                candidate_partner["id"] if assigned_visible else None
            ),
            "delivery_status": delivery_status,
            "assigned_at": _iso(assigned_visible),
            "dispatched_at": _iso(dispatched_visible),
            "delivered_at": _iso(delivered_visible),
            "created_at": _iso(created_at),
        })

        if delivered_visible is not None:
            for item in plan["items"]:
                stock_key = f"{warehouse_id}:{item['product_id']}"
                inventory_events[stock_key].append(
                    (delivered_visible, 0, -item["quantity"])
                )

        label_status, label_value, label_reason = _label_for(
            delivered_visible, promised_at
        )
        labels.append({
            "order_id": order_id,
            "promised_delivery_at": _iso(promised_at),
            "delivered_at": _iso(delivered_visible),
            "delivery_status_at_cutoff": delivery_status,
            "label_status": label_status,
            "target_sla_breach": label_value,
            "label_reason": label_reason,
            "as_of_utc": _iso(AS_OF),
        })

        if rng.random() < 0.10:
            if stockout_products:
                exception_type = "INVENTORY_DELAY"
                severity = "HIGH"
                description = (
                    "Synthetic scenario: simulated replenishment delay "
                    "affected one or more order lines."
                )
                detected_at = min(
                    created_at + timedelta(hours=max(1.0, inventory_wait_hours)),
                    AS_OF,
                )
            elif warehouse_load_at_order >= 4:
                exception_type = "WAREHOUSE_QUEUE"
                severity = "MEDIUM"
                description = (
                    "Synthetic scenario: simulated warehouse queue exceeded "
                    "the generated workload threshold."
                )
                detected_at = min(
                    created_at + timedelta(hours=max(1.0, queue_hours)),
                    AS_OF,
                )
            else:
                exception_type = "TRANSIT_DELAY"
                severity = "MEDIUM"
                description = (
                    "Synthetic scenario: generated transit duration exceeded "
                    "the simulated expected range."
                )
                detected_at = min(
                    max(created_at, promised_at)
                    if promised_at <= AS_OF
                    else created_at + timedelta(hours=1),
                    AS_OF,
                )
            delivered_for_exception = delivered_visible
            if (
                delivered_for_exception is not None
                and detected_at > delivered_for_exception
            ):
                detected_at = delivered_for_exception
            exception_status = rng.choices(
                ("RESOLVED", "IN_PROGRESS", "OPEN"),
                weights=(0.65, 0.25, 0.10),
                k=1,
            )[0]
            resolved_at = None
            if (
                exception_status == "RESOLVED"
                and delivered_for_exception is not None
            ):
                resolved_at = max(detected_at, delivered_for_exception)
            elif exception_status == "RESOLVED":
                exception_status = "IN_PROGRESS"
            exceptions.append({
                "id": _id(seed, "exception", order_number),
                "order_id": order_id,
                "delivery_id": delivery_id,
                "exception_type": exception_type,
                "severity": severity,
                "description": description,
                "exception_status": exception_status,
                "detected_at": _iso(detected_at),
                "resolved_at": _iso(resolved_at),
            })

        if pack_completed_at <= AS_OF:
            snapshot_internal.append({
                "order_id": order_id,
                "warehouse_id": warehouse_id,
                "_prediction_at": pack_completed_at,
                "_created_at": created_at,
                "_promised_at": promised_at,
                "_candidate_partner_id": candidate_partner["id"],
                "_partner_state": partner_state,
                "_estimated_distance_km": estimated_distance_km,
                "_item_rows": plan["items"],
                "_item_count": item_count,
                "_total_units": units_total,
                "_pick_minutes": round(pick_hours * 60, 2),
                "_pack_minutes": round(pack_hours * 60, 2),
                "_inventory_stockout_products": stockout_products,
            })

        states.append({
            "warehouse_id": warehouse_id,
            "created_at": created_at,
            "pack_completed_at": pack_completed_at,
        })

    _build_workload_snapshots(snapshot_internal, states)
    inventory_history = _inventory_history(
        initial_inventory, inventory_events
    )

    feature_snapshots = []
    for snapshot in sorted(
        snapshot_internal, key=lambda row: row["_prediction_at"]
    ):
        prediction_at = snapshot["_prediction_at"]
        available_units = 0
        reserved_units = 0
        for item in snapshot["_item_rows"]:
            stock_key = (
                f"{snapshot['warehouse_id']}:{item['product_id']}"
            )
            available, reserved = _inventory_at(
                stock_key, prediction_at, initial_inventory, inventory_history
            )
            available_units += available
            reserved_units += reserved
        feature_snapshots.append({
            "order_id": snapshot["order_id"],
            "warehouse_id": snapshot["warehouse_id"],
            "prediction_at": _iso(prediction_at),
            "simulated_candidate_partner_id": (
                snapshot["_candidate_partner_id"]
            ),
            "simulated_order_age_hours": round(
                (prediction_at - snapshot["_created_at"]).total_seconds()
                / 3600,
                3,
            ),
            "simulated_promised_lead_hours": round(
                (snapshot["_promised_at"] - snapshot["_created_at"])
                .total_seconds() / 3600,
                3,
            ),
            "simulated_item_count": snapshot["_item_count"],
            "simulated_total_units": snapshot["_total_units"],
            "simulated_pick_duration_minutes": snapshot["_pick_minutes"],
            "simulated_pack_duration_minutes": snapshot["_pack_minutes"],
            "simulated_inventory_available_units": available_units,
            "simulated_inventory_reserved_units": reserved_units,
            "simulated_inventory_stockout_products": (
                snapshot["_inventory_stockout_products"]
            ),
            "simulated_warehouse_open_orders": (
                snapshot["simulated_warehouse_open_orders"]
            ),
            "simulated_partner_availability": snapshot["_partner_state"],
            "simulated_estimated_distance_km": (
                snapshot["_estimated_distance_km"]
            ),
            "simulated_hour_of_day": prediction_at.hour,
            "simulated_weekday": prediction_at.weekday(),
        })

    inventory_by_key = {
        f"{row['warehouse_id']}:{row['product_id']}": row
        for row in inventory
    }
    for key, row in inventory_by_key.items():
        available, reserved = _inventory_at(
            key, AS_OF, initial_inventory, inventory_history
        )
        row["available_quantity"] = available
        row["reserved_quantity"] = reserved

    dataset = {
        "warehouses": warehouses,
        "products": products,
        "inventory": inventory,
        "delivery_partners": partners,
        "orders": orders,
        "order_items": order_items,
        "pick_pack_tasks": tasks,
        "deliveries": deliveries,
        "exceptions": exceptions,
        "feature_snapshots": feature_snapshots,
        "sla_labels": labels,
    }
    validate_dataset(dataset, enforce_breach_range=(order_count >= 1_000))
    return dataset


def validate_dataset(
    dataset: dict[str, list[dict[str, Any]]],
    enforce_breach_range: bool = True,
) -> dict[str, Any]:
    for name, columns in CSV_COLUMNS.items():
        if name not in dataset:
            raise ValueError(f"Missing dataset table: {name}")
        for row_number, row in enumerate(dataset[name], start=1):
            missing = [
                field for field in REQUIRED_FIELDS.get(name, ())
                if row.get(field) in (None, "")
            ]
            if missing:
                raise ValueError(
                    f"{name} row {row_number} missing required fields: "
                    f"{', '.join(missing)}"
                )
            unexpected = set(row) - set(columns)
            if unexpected:
                raise ValueError(
                    f"{name} row {row_number} has unexpected fields: "
                    f"{', '.join(sorted(unexpected))}"
                )

    ids_by_table = {}
    for table in (
        "warehouses", "products", "inventory", "delivery_partners",
        "orders", "order_items", "pick_pack_tasks", "deliveries",
        "exceptions",
    ):
        ids = [row["id"] for row in dataset[table]]
        if len(ids) != len(set(ids)):
            raise ValueError(f"Duplicate primary key in {table}")
        ids_by_table[table] = set(ids)

    for table, field in (
        ("warehouses", "warehouse_code"),
        ("products", "product_code"),
        ("delivery_partners", "partner_code"),
        ("orders", "order_number"),
    ):
        values = [row[field] for row in dataset[table]]
        if len(values) != len(set(values)):
            raise ValueError(f"Duplicate {field} in {table}")

    warehouse_ids = ids_by_table["warehouses"]
    product_ids = ids_by_table["products"]
    partner_ids = ids_by_table["delivery_partners"]
    order_ids = ids_by_table["orders"]
    delivery_ids = ids_by_table["deliveries"]
    deliveries_by_order = Counter()
    item_counts = Counter()
    task_types_by_order: dict[str, set[str]] = defaultdict(set)
    tasks_by_order: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)

    for partner in dataset["delivery_partners"]:
        if partner["availability_status"] not in PARTNER_STATES:
            raise ValueError("Unknown delivery partner availability status")

    for order in dataset["orders"]:
        if order["order_status"] not in ORDER_STATUSES:
            raise ValueError(f"Unknown order status for {order['order_number']}")
        if order["warehouse_id"] not in warehouse_ids:
            raise ValueError(f"Invalid warehouse FK for {order['order_number']}")
        created = _parse(order["created_at"])
        promised = _parse(order["promised_delivery_at"])
        updated = _parse(order["updated_at"])
        if not created <= updated <= AS_OF:
            raise ValueError(f"Invalid order timestamps for {order['order_number']}")
        if promised <= created:
            raise ValueError(f"Promise must follow order creation: {order['order_number']}")

    for item in dataset["order_items"]:
        if item["order_id"] not in order_ids:
            raise ValueError("Invalid order-item order FK")
        if item["product_id"] not in product_ids:
            raise ValueError("Invalid order-item product FK")
        if int(item["quantity"]) <= 0 or float(item["unit_price"]) < 0:
            raise ValueError("Invalid order-item quantity or price")
        item_counts[item["order_id"]] += 1

    for row in dataset["inventory"]:
        if row["warehouse_id"] not in warehouse_ids:
            raise ValueError("Invalid inventory warehouse FK")
        if row["product_id"] not in product_ids:
            raise ValueError("Invalid inventory product FK")
        if int(row["available_quantity"]) < 0 or int(row["reserved_quantity"]) < 0:
            raise ValueError("Inventory quantities must be nonnegative")
    inventory_pairs = [
        (row["warehouse_id"], row["product_id"])
        for row in dataset["inventory"]
    ]
    if len(inventory_pairs) != len(set(inventory_pairs)):
        raise ValueError("Duplicate warehouse/product inventory pair")

    order_by_id = {row["id"]: row for row in dataset["orders"]}
    delivery_by_id = {row["id"]: row for row in dataset["deliveries"]}
    for task in dataset["pick_pack_tasks"]:
        if task["order_id"] not in order_ids:
            raise ValueError("Invalid pick/pack task order FK")
        if task["task_type"] not in {"PICK", "PACK"}:
            raise ValueError("Unsupported pick/pack task type")
        if task["task_type"] in tasks_by_order[task["order_id"]]:
            raise ValueError("Duplicate pick/pack task type for an order")
        tasks_by_order[task["order_id"]][task["task_type"]] = task
        task_types_by_order[task["order_id"]].add(task["task_type"])
        created = _parse(task["created_at"])
        started = (
            _parse(task["started_at"]) if task["started_at"] else None
        )
        completed = (
            _parse(task["completed_at"]) if task["completed_at"] else None
        )
        if started and not created <= started <= AS_OF:
            raise ValueError("Invalid pick/pack task start timestamp")
        if completed and (
            started is None or not started <= completed <= AS_OF
        ):
            raise ValueError("Invalid pick/pack task completion timestamp")
    for order_id in order_ids:
        if task_types_by_order[order_id] != {"PICK", "PACK"}:
            raise ValueError("Each order must have one PICK and one PACK task")
        if not 1 <= item_counts[order_id] <= 5:
            raise ValueError("Each order must have between one and five items")

    for delivery in dataset["deliveries"]:
        if delivery["delivery_status"] not in DELIVERY_STATUSES:
            raise ValueError("Unknown delivery status")
        if delivery["order_id"] not in order_ids:
            raise ValueError("Invalid delivery order FK")
        deliveries_by_order[delivery["order_id"]] += 1
        if (
            delivery["delivery_partner_id"] is not None
            and delivery["delivery_partner_id"] not in partner_ids
        ):
            raise ValueError("Invalid delivery partner FK")
        created = _parse(delivery["created_at"])
        assigned = _parse(delivery["assigned_at"]) if delivery["assigned_at"] else None
        dispatched = (
            _parse(delivery["dispatched_at"])
            if delivery["dispatched_at"] else None
        )
        delivered = (
            _parse(delivery["delivered_at"])
            if delivery["delivered_at"] else None
        )
        if assigned and not created <= assigned <= AS_OF:
            raise ValueError("Invalid delivery assignment timestamp")
        if dispatched and (
            assigned is None or not assigned <= dispatched <= AS_OF
        ):
            raise ValueError("Invalid delivery dispatch timestamp")
        if delivered and (
            dispatched is None or not dispatched <= delivered <= AS_OF
        ):
            raise ValueError("Invalid delivery completion timestamp")
        expected_status = (
            "DELIVERED" if delivered else
            "IN_TRANSIT" if dispatched else
            "ASSIGNED" if assigned else
            "PENDING"
        )
        if delivery["delivery_status"] != expected_status:
            raise ValueError("Delivery status does not match cutoff timestamps")
        if (assigned is None) != (delivery["delivery_partner_id"] is None):
            raise ValueError("Delivery partner must match assignment state")
    if any(count != 1 for count in deliveries_by_order.values()):
        raise ValueError("Each generated order must have exactly one delivery")
    if set(deliveries_by_order) != order_ids:
        raise ValueError("Every generated order must have a delivery row")

    for exception in dataset["exceptions"]:
        if exception["order_id"] not in order_ids:
            raise ValueError("Invalid exception order FK")
        if (
            exception["delivery_id"] is not None
            and exception["delivery_id"] not in delivery_ids
        ):
            raise ValueError("Invalid exception delivery FK")
        if (
            exception["delivery_id"] is not None
            and delivery_by_id[exception["delivery_id"]]["order_id"]
            != exception["order_id"]
        ):
            raise ValueError("Exception delivery belongs to another order")
        detected = _parse(exception["detected_at"])
        resolved = (
            _parse(exception["resolved_at"])
            if exception["resolved_at"] else None
        )
        order_created = _parse(order_by_id[exception["order_id"]]["created_at"])
        if not order_created <= detected <= AS_OF:
            raise ValueError("Invalid exception detection timestamp")
        if resolved and not detected <= resolved <= AS_OF:
            raise ValueError("Invalid exception resolution timestamp")
        if (exception["exception_status"] == "RESOLVED") != (
            resolved is not None
        ):
            raise ValueError("Resolved exception status/timestamp mismatch")

    snapshot_ids = [row["order_id"] for row in dataset["feature_snapshots"]]
    if len(snapshot_ids) != len(set(snapshot_ids)):
        raise ValueError("Duplicate feature snapshot for an order")
    if not set(snapshot_ids).issubset(order_ids):
        raise ValueError("Invalid feature snapshot order FK")
    snapshots_by_order = {
        row["order_id"]: row for row in dataset["feature_snapshots"]
    }
    for snapshot in dataset["feature_snapshots"]:
        if snapshot["warehouse_id"] not in warehouse_ids:
            raise ValueError("Invalid feature snapshot warehouse FK")
        if snapshot["simulated_candidate_partner_id"] not in partner_ids:
            raise ValueError("Invalid feature snapshot candidate partner FK")
        prediction_at = _parse(snapshot["prediction_at"])
        if prediction_at > AS_OF:
            raise ValueError("Feature snapshot cannot be after the cutoff")
        order = order_by_id[snapshot["order_id"]]
        if snapshot["warehouse_id"] != order["warehouse_id"]:
            raise ValueError("Feature snapshot warehouse differs from its order")
        if prediction_at < _parse(order["created_at"]):
            raise ValueError("Feature snapshot predates its order")
        pick_task = tasks_by_order[snapshot["order_id"]]["PICK"]
        pack_task = tasks_by_order[snapshot["order_id"]]["PACK"]
        pick_completed = (
            _parse(pick_task["completed_at"])
            if pick_task["completed_at"] else None
        )
        pack_completed = (
            _parse(pack_task["completed_at"])
            if pack_task["completed_at"] else None
        )
        if (
            pick_completed is None
            or pack_completed is None
            or pick_completed > prediction_at
            or pack_completed != prediction_at
        ):
            raise ValueError(
                "Feature snapshot must be at pack completion after both tasks"
            )
    forbidden_features = {
        "delivered_at", "actual_delivered_at", "delivery_status",
        "target_sla_breach", "label_status", "exception_status",
    }
    if forbidden_features.intersection(CSV_COLUMNS["feature_snapshots"]):
        raise ValueError("Outcome or final-status leakage in feature snapshots")

    labels_by_order = {row["order_id"]: row for row in dataset["sla_labels"]}
    delivery_by_order = {
        row["order_id"]: row for row in dataset["deliveries"]
    }
    if len(labels_by_order) != len(dataset["sla_labels"]):
        raise ValueError("Duplicate SLA label for an order")
    if set(labels_by_order) != order_ids:
        raise ValueError("Every generated order must have exactly one SLA label")
    for order_id, label in labels_by_order.items():
        order = order_by_id[order_id]
        promised = _parse(label["promised_delivery_at"])
        delivered = _parse(label["delivered_at"]) if label["delivered_at"] else None
        if promised != _parse(order["promised_delivery_at"]):
            raise ValueError("SLA label promise differs from order record")
        delivery = delivery_by_order[order_id]
        if (
            label["delivered_at"] != delivery["delivered_at"]
            or label["delivery_status_at_cutoff"] != delivery["delivery_status"]
        ):
            raise ValueError("SLA label outcome differs from delivery record")
        expected_status, expected_target, expected_reason = _label_for(
            delivered, promised
        )
        if (
            label["label_status"] != expected_status
            or label["target_sla_breach"] != expected_target
            or label["label_reason"] != expected_reason
        ):
            raise ValueError(f"Incorrect SLA label for {order['order_number']}")
        if label["as_of_utc"] != _iso(AS_OF):
            raise ValueError("Unexpected SLA label cutoff")
        if label["label_status"] == "CENSORED" and order_id in snapshots_by_order:
            if promised <= AS_OF:
                raise ValueError("A past-due undelivered order cannot be censored")

    counts = Counter(
        row["target_sla_breach"]
        for row in dataset["sla_labels"]
        if row["target_sla_breach"] in (0, 1)
    )
    labeled_count = counts[0] + counts[1]
    breach_rate = counts[1] / labeled_count if labeled_count else 0.0
    if counts[0] == 0 or counts[1] == 0:
        raise ValueError("Both on-time and breached labels must be present")
    if enforce_breach_range and not 0.10 <= breach_rate <= 0.50:
        raise ValueError(
            f"Breached class fraction {breach_rate:.3f} is outside 10%-50%"
        )
    if len(dataset["sla_labels"]) != len(dataset["orders"]):
        raise ValueError("SLA label row count must match order row count")

    trainable_counts = Counter(
        label["target_sla_breach"]
        for order_id, label in labels_by_order.items()
        if order_id in snapshots_by_order
        and label["target_sla_breach"] in (0, 1)
    )
    trainable_total = trainable_counts[0] + trainable_counts[1]
    return {
        "order_count": len(dataset["orders"]),
        "record_counts": {
            name: len(dataset[name]) for name in CSV_COLUMNS
        },
        "sla_label_distribution": {
            "on_time": counts[0],
            "breached": counts[1],
            "censored": sum(
                row["label_status"] == "CENSORED"
                for row in dataset["sla_labels"]
            ),
            "labeled_total": labeled_count,
            "breach_rate": round(breach_rate, 6),
        },
        "training_ready_label_distribution": {
            "on_time": trainable_counts[0],
            "breached": trainable_counts[1],
            "labeled_total": trainable_total,
            "breach_rate": round(
                trainable_counts[1] / trainable_total, 6
            ) if trainable_total else None,
        },
        "feature_snapshots_without_label": sum(
            labels_by_order[order_id]["target_sla_breach"] is None
            for order_id in snapshots_by_order
        ),
    }


def _write_csv(path: Path, columns: tuple[str, ...], rows: list[dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, extrasaction="raise")
        writer.writeheader()
        writer.writerows(rows)


def write_dataset(
    dataset: dict[str, list[dict[str, Any]]],
    output_path: Path,
    seed: int = SEED,
) -> Path:
    summary = validate_dataset(dataset, enforce_breach_range=False)
    destination = output_path.resolve()
    if destination.exists():
        raise FileExistsError(
            f"Refusing to overwrite existing output path: {destination}"
        )
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = Path(tempfile.mkdtemp(
        prefix=".synthetic-operational-",
        dir=destination.parent,
    ))
    try:
        for name, columns in CSV_COLUMNS.items():
            _write_csv(temporary_path / f"{name}.csv", columns, dataset[name])
        metadata = {
            "dataset_name": "MacroOps synthetic operational dataset",
            "dataset_version": "synthetic-operational-v1",
            "synthetic_only": True,
            "seed": seed,
            "window_start_utc": _iso(WINDOW_START),
            "as_of_utc": _iso(AS_OF),
            "database_accessed": False,
            "database_writes_performed": False,
            "model_training_performed": False,
            "record_counts": summary["record_counts"],
            "sla_label_distribution": summary["sla_label_distribution"],
            "training_ready_label_distribution": (
                summary["training_ready_label_distribution"]
            ),
            "feature_snapshots_without_label": (
                summary["feature_snapshots_without_label"]
            ),
            "feature_field_provenance": FEATURE_PROVENANCE,
        }
        with (temporary_path / "dataset_summary.json").open(
            "w", encoding="utf-8"
        ) as handle:
            json.dump(metadata, handle, indent=2, sort_keys=True)
            handle.write("\n")
        os.rename(temporary_path, destination)
    except Exception:
        if temporary_path.exists():
            shutil.rmtree(temporary_path)
        raise
    return destination


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Generate a deterministic, synthetic-only MacroOps dataset as CSV. "
            "This command does not connect to PostgreSQL."
        )
    )
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--orders", type=int, default=ORDER_COUNT)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument(
        "--validate-only",
        action="store_true",
        help="Generate in memory and print validation summary without writing files.",
    )
    return parser.parse_args()


def main() -> None:
    args = _parse_args()
    dataset = generate_dataset(seed=args.seed, order_count=args.orders)
    summary = validate_dataset(dataset)
    if args.validate_only:
        print(json.dumps(summary, indent=2, sort_keys=True))
        return
    output_path = write_dataset(dataset, args.output, seed=args.seed)
    summary["output_path"] = str(output_path)
    print(json.dumps(summary, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
