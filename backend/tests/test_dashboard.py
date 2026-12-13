import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from app.api.routes.dashboard import get_dashboard_overview
from app.services.retrieval_service import ACTIVE_DELIVERY_STATUSES


class DashboardMetricTests(unittest.TestCase):
    def test_active_deliveries_use_the_shared_assigned_and_in_transit_statuses(self):
        test_delivery_statuses = [
            "PENDING",
            "ASSIGNED",
            "DISPATCHED",
            "IN_TRANSIT",
            "DELIVERED",
        ]
        observed_statuses = None
        observed_active_query = None

        def scalar(statement):
            nonlocal observed_statuses, observed_active_query
            if "delivery_status" not in str(statement):
                return 0

            observed_active_query = str(statement)
            compiled_values = statement.compile().params.values()
            observed_statuses = next(
                (
                    frozenset(value)
                    for value in compiled_values
                    if isinstance(value, (tuple, list, set, frozenset))
                ),
                None,
            )
            return sum(
                status in observed_statuses
                for status in test_delivery_statuses
            )

        db = SimpleNamespace(
            scalar=scalar,
            execute=lambda statement: SimpleNamespace(all=lambda: []),
        )

        result = get_dashboard_overview(db)

        self.assertEqual(observed_statuses, ACTIVE_DELIVERY_STATUSES)
        self.assertNotIn("PENDING", observed_statuses)
        self.assertEqual(result["active_deliveries"], 3)
        self.assertIn("deliveries.delivered_at IS NULL", observed_active_query)

    def test_sla_rate_excludes_completed_records_with_unclassifiable_timestamps(self):
        created_at = datetime(2026, 12, 1, tzinfo=timezone.utc)
        delivery_created_at = created_at + timedelta(hours=1)
        assigned_at = delivery_created_at + timedelta(minutes=5)
        dispatched_at = assigned_at + timedelta(minutes=5)
        promised_at = created_at + timedelta(days=2)
        rows = [
            (
                created_at,
                promised_at,
                "DELIVERED",
                delivery_created_at,
                assigned_at,
                dispatched_at,
                promised_at - timedelta(minutes=1),
            ),
            (
                created_at,
                None,
                "DELIVERED",
                delivery_created_at,
                assigned_at,
                dispatched_at,
                promised_at + timedelta(minutes=1),
            ),
        ]
        db = SimpleNamespace(
            scalar=lambda statement: 0,
            execute=lambda statement: SimpleNamespace(all=lambda: rows),
        )

        result = get_dashboard_overview(db)["sla_performance"]

        self.assertEqual(result["completed_deliveries"], 2)
        self.assertEqual(result["sla_evaluable_completed_deliveries"], 1)
        self.assertEqual(result["unclassified_completed_deliveries"], 1)
        self.assertEqual(result["on_time_completed_deliveries"], 1)
        self.assertEqual(result["on_time_rate"], 100.0)
        self.assertEqual(result["unclassified_deliveries"], 1)


if __name__ == "__main__":
    unittest.main()
