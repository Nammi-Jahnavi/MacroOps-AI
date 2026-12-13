import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock

from app.api.routes.dashboard import get_dashboard_overview
from app.services.operations_service import get_operations_overview


class OperationsOverviewTests(unittest.TestCase):
    def test_operations_aggregates_pipeline_workload_inventory_and_activity(self):
        now = datetime(2026, 12, 12, 12, 0, tzinfo=timezone.utc)
        warehouse = SimpleNamespace(
            id="warehouse-1",
            warehouse_code="WH-1",
            name="Central Warehouse",
            city="Pune",
        )
        order_rows = [
            SimpleNamespace(
                order_status="PLACED",
                warehouse_id=warehouse.id,
                created_at=now - timedelta(hours=2),
            ),
            SimpleNamespace(
                order_status="IN_PROGRESS",
                warehouse_id=warehouse.id,
                created_at=now - timedelta(days=1),
            ),
        ]
        task_rows = [
            SimpleNamespace(
                task_type="PICK",
                task_status="PENDING",
                created_at=now - timedelta(hours=1),
                warehouse_id=warehouse.id,
            ),
            SimpleNamespace(
                task_type="PACK",
                task_status="IN_PROGRESS",
                created_at=now - timedelta(days=1),
                warehouse_id=warehouse.id,
            ),
            SimpleNamespace(
                task_type="PACK",
                task_status="COMPLETED",
                created_at=now - timedelta(days=8),
                warehouse_id=warehouse.id,
            ),
        ]
        inventory_rows = [
            SimpleNamespace(
                warehouse_code="WH-1",
                warehouse_name="Central Warehouse",
                product_code="SKU-EMPTY",
                product_name="Empty Stock Product",
                available_quantity=0,
                reserved_quantity=3,
                updated_at=now,
            ),
            SimpleNamespace(
                warehouse_code="WH-1",
                warehouse_name="Central Warehouse",
                product_code="SKU-AVAILABLE",
                product_name="Available Product",
                available_quantity=12,
                reserved_quantity=2,
                updated_at=now,
            ),
        ]
        db = Mock()
        db.execute.side_effect = [
            SimpleNamespace(
                scalars=lambda: SimpleNamespace(all=lambda: [warehouse])
            ),
            SimpleNamespace(all=lambda: order_rows),
            SimpleNamespace(all=lambda: task_rows),
            SimpleNamespace(all=lambda: inventory_rows),
        ]

        result = get_operations_overview(db, now=now)

        self.assertEqual(
            result["order_status_distribution"],
            [
                {"status": "IN_PROGRESS", "count": 1},
                {"status": "PLACED", "count": 1},
            ],
        )
        self.assertEqual(
            result["fulfillment_workload"],
            {
                "total_tasks": 3,
                "pending_tasks": 1,
                "in_progress_tasks": 1,
                "completed_tasks": 1,
                "open_tasks_by_warehouse": [
                    {
                        "warehouse_code": "WH-1",
                        "warehouse_name": "Central Warehouse",
                        "open_task_count": 2,
                    }
                ],
            },
        )
        self.assertEqual(
            result["inventory_summary"],
            {
                "inventory_records": 2,
                "available_units": 12,
                "reserved_units": 5,
                "zero_available_records": 1,
                "shortage_signal": (
                    "Only records with zero available quantity are flagged; "
                    "no reorder threshold is recorded."
                ),
            },
        )
        self.assertEqual(result["warehouses"][0]["order_count"], 2)
        self.assertEqual(result["warehouses"][0]["open_task_count"], 2)
        self.assertEqual(result["zero_available_inventory"][0]["product_code"], "SKU-EMPTY")
        self.assertEqual(result["daily_activity"][0]["orders_created"], 0)
        self.assertEqual(result["daily_activity"][-1]["orders_created"], 1)
        self.assertEqual(result["daily_activity"][-1]["tasks_created"], 1)
        self.assertTrue(any("status transitions" in note for note in result["data_limitations"]))

    def test_executive_dashboard_includes_delivery_sla_and_inventory_totals(self):
        now = datetime.now(timezone.utc)
        order_created = now - timedelta(days=3)
        delivery_created = now - timedelta(days=2)
        assigned = delivery_created + timedelta(minutes=5)
        dispatched = assigned + timedelta(minutes=5)
        sla_rows = [
            (
                order_created,
                now - timedelta(minutes=30),
                "DELIVERED",
                delivery_created,
                assigned,
                dispatched,
                now - timedelta(hours=1),
            ),
            (
                order_created,
                now + timedelta(minutes=30),
                "IN_TRANSIT",
                delivery_created,
                assigned,
                dispatched,
                None,
            ),
            (
                order_created,
                now - timedelta(hours=2),
                "DELIVERED",
                delivery_created,
                assigned,
                dispatched,
                now - timedelta(hours=1),
            ),
            (
                order_created,
                now - timedelta(minutes=90),
                "IN_TRANSIT",
                delivery_created,
                assigned,
                dispatched,
                None,
            ),
        ]
        db = Mock()
        db.scalar.side_effect = [100, 8, 40, 4, 12, 50, 80, 28, 250, 45, 3]
        db.execute.return_value.all.return_value = sla_rows

        result = get_dashboard_overview(db)

        self.assertEqual(result["total_orders"], 100)
        self.assertEqual(result["pending_orders"], 8)
        self.assertEqual(result["total_deliveries"], 80)
        self.assertEqual(result["total_delivery_partners"], 28)
        self.assertEqual(result["available_inventory_units"], 250)
        self.assertEqual(result["reserved_inventory_units"], 45)
        self.assertEqual(result["zero_available_inventory_records"], 3)
        self.assertEqual(
            result["sla_performance"],
            {
                "on_time_rate": 50.0,
                "completed_deliveries": 2,
                "on_time_completed_deliveries": 1,
                "late_completed_deliveries": 1,
                "at_risk_deliveries": 1,
                "breached_deliveries": 2,
                "unclassified_deliveries": 0,
                "sla_evaluable_completed_deliveries": 2,
                "unclassified_completed_deliveries": 0,
            },
        )


if __name__ == "__main__":
    unittest.main()
