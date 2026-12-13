import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock, patch

from app.api.routes.sla import get_orders_sla
from app.services.sla_service import calculate_sla_status
from app.services import rag_service, retrieval_service


class SlaOrdersRouteTests(unittest.TestCase):
    def test_sla_rows_include_delivery_identity_and_null_for_missing_delivery(self):
        created_at = datetime(2026, 12, 12, 10, 0, tzinfo=timezone.utc)
        promised_at = datetime(2026, 12, 13, 10, 0, tzinfo=timezone.utc)
        order = SimpleNamespace(
            id="10000000-0000-0000-0000-000000000001",
            order_number="SYN-ORD-MULTI",
            order_status="PLACED",
            created_at=created_at,
            promised_delivery_at=promised_at,
        )
        first_delivery = SimpleNamespace(
            id="20000000-0000-0000-0000-000000000001",
            delivered_at=None,
            delivery_status="IN_TRANSIT",
            created_at=created_at,
            assigned_at=None,
            dispatched_at=None,
        )
        second_delivery = SimpleNamespace(
            id="20000000-0000-0000-0000-000000000002",
            delivered_at=None,
            delivery_status="IN_TRANSIT",
            created_at=created_at,
            assigned_at=None,
            dispatched_at=None,
        )
        order_without_delivery = SimpleNamespace(
            id="10000000-0000-0000-0000-000000000002",
            order_number="SYN-ORD-NO-DELIVERY",
            order_status="PLACED",
            created_at=created_at,
            promised_delivery_at=promised_at,
        )
        db = Mock()
        db.execute.return_value.all.return_value = [
            (order, first_delivery),
            (order, second_delivery),
            (order_without_delivery, None),
        ]
        unknown_sla = {
            "sla_status": "UNKNOWN",
            "minutes_remaining": None,
            "minutes_overdue": None,
        }

        with patch(
            "app.api.routes.sla.calculate_validated_sla_status",
            return_value=unknown_sla,
        ):
            result = get_orders_sla(db)

        self.assertEqual(result["total_orders"], 3)
        self.assertEqual(
            [row["delivery_id"] for row in result["orders"]],
            [
                first_delivery.id,
                second_delivery.id,
                None,
            ],
        )
        self.assertEqual(
            [row["sla_status"] for row in result["orders"]],
            ["UNKNOWN", "UNKNOWN", "UNKNOWN"],
        )


class SlaOverdueTests(unittest.TestCase):
    def test_delivered_breach_has_separate_actual_overdue_duration(self):
        promised = datetime(2025, 1, 1, 10, 0, tzinfo=timezone.utc)
        delivered = datetime(2025, 1, 1, 11, 30, tzinfo=timezone.utc)

        result = calculate_sla_status(promised, delivered)

        self.assertEqual(result["sla_status"], "BREACHED")
        self.assertIsNone(result["minutes_remaining"])
        self.assertEqual(result["minutes_overdue"], 90)

    def test_delivered_on_time_minutes_overdue_is_zero(self):
        promised = datetime(2025, 1, 1, 12, 0, tzinfo=timezone.utc)
        delivered = datetime(2025, 1, 1, 11, 30, tzinfo=timezone.utc)

        result = calculate_sla_status(promised, delivered)

        self.assertEqual(result["sla_status"], "ON_TIME")
        self.assertIsNone(result["minutes_remaining"])
        self.assertEqual(result["minutes_overdue"], 0)

    def test_undelivered_breach_preserves_negative_remaining(self):
        promised = datetime(2025, 1, 1, 10, 0, tzinfo=timezone.utc)
        now = datetime(2025, 1, 1, 11, 0, tzinfo=timezone.utc)

        result = calculate_sla_status(promised, None, now=now)

        self.assertEqual(result["sla_status"], "BREACHED")
        self.assertEqual(result["minutes_remaining"], -60)
        self.assertEqual(result["minutes_overdue"], 60)


class RetrievalOptimizationTests(unittest.TestCase):
    def test_partner_retrieval_uses_two_database_queries_not_per_partner_queries(self):
        partner_a = SimpleNamespace(
            id="partner-a",
            partner_code="P-1",
            display_name="Partner A",
            availability_status="available",
        )
        partner_b = SimpleNamespace(
            id="partner-b",
            partner_code="P-2",
            display_name="Partner B",
            availability_status="ON_CALL",
        )
        db = Mock()
        db.execute.side_effect = [
            SimpleNamespace(
                scalars=lambda: SimpleNamespace(
                    all=lambda: [partner_a, partner_b]
                )
            ),
            SimpleNamespace(
                all=lambda: [
                    (
                        "partner-a",
                        "DELIVERED",
                        datetime(2025, 1, 1, 11, 0, tzinfo=timezone.utc),
                    ),
                    ("partner-a", "IN_TRANSIT", None),
                    ("partner-b", "PENDING", None),
                ]
            ),
        ]

        records = retrieval_service.retrieve_delivery_partner_data(db)

        self.assertEqual(db.execute.call_count, 2)
        self.assertEqual(records[0]["total_deliveries"], 2)
        self.assertEqual(records[0]["active_deliveries"], 1)
        self.assertEqual(records[0]["completed_deliveries"], 1)
        self.assertEqual(records[1]["total_deliveries"], 1)
        self.assertEqual(records[0]["availability_status"], "AVAILABLE")
        self.assertEqual(records[1]["availability_status"], "UNKNOWN")

    def test_partner_sla_rate_excludes_completed_records_with_unknown_sla(self):
        partner = SimpleNamespace(
            id="partner-a",
            partner_code="P-1",
            display_name="Partner A",
            availability_status="AVAILABLE",
        )
        order_created = datetime(2024, 12, 30, 10, 0, tzinfo=timezone.utc)
        delivery_created = datetime(2024, 12, 31, 10, 0, tzinfo=timezone.utc)
        assigned = delivery_created + timedelta(minutes=5)
        dispatched = assigned + timedelta(minutes=5)
        valid_order = SimpleNamespace(
            id="order-valid",
            order_number="ORD-VALID",
            created_at=order_created,
            promised_delivery_at=datetime(
                2025, 1, 1, 10, 0, tzinfo=timezone.utc
            ),
        )
        valid_delivery = SimpleNamespace(
            id="delivery-valid",
            delivery_status="DELIVERED",
            created_at=delivery_created,
            assigned_at=assigned,
            dispatched_at=dispatched,
            delivered_at=datetime(
                2025, 1, 1, 9, 0, tzinfo=timezone.utc
            ),
        )
        invalid_order = SimpleNamespace(
            id="order-invalid",
            order_number="ORD-INVALID",
            created_at=order_created,
            promised_delivery_at=None,
        )
        invalid_delivery = SimpleNamespace(
            id="delivery-invalid",
            delivery_status="DELIVERED",
            created_at=delivery_created,
            assigned_at=assigned,
            dispatched_at=dispatched,
            delivered_at=datetime(
                2025, 1, 1, 9, 0, tzinfo=timezone.utc
            ),
        )
        db = Mock()
        db.execute.return_value.all.return_value = [
            (partner, valid_delivery, valid_order),
            (partner, invalid_delivery, invalid_order),
        ]

        records = retrieval_service.retrieve_partner_performance_data(db)

        self.assertEqual(records[0]["completed_deliveries"], 2)
        self.assertEqual(records[0]["on_time_completed_deliveries"], 1)
        self.assertEqual(records[0]["on_time_delivery_rate"], 100.0)

    def test_delivery_retrieval_includes_actual_overdue_field(self):
        promised = datetime(2025, 1, 1, 10, 0, tzinfo=timezone.utc)
        delivered = datetime(2025, 1, 1, 11, 0, tzinfo=timezone.utc)
        order_created = datetime(2024, 12, 30, 10, 0, tzinfo=timezone.utc)
        delivery_created = datetime(2024, 12, 31, 10, 0, tzinfo=timezone.utc)
        assigned = datetime(2024, 12, 31, 11, 0, tzinfo=timezone.utc)
        dispatched = datetime(2024, 12, 31, 12, 0, tzinfo=timezone.utc)
        db = Mock()
        db.execute.return_value.all.return_value = [
            SimpleNamespace(
                id="00000000-0000-0000-0000-000000000001",
                order_number="ORD-1",
                order_status="DELIVERED",
                order_created_at=order_created,
                promised_delivery_at=promised,
                delivery_id="00000000-0000-0000-0000-000000000002",
                delivery_status="DELIVERED",
                delivery_created_at=delivery_created,
                assigned_at=assigned,
                dispatched_at=dispatched,
                delivered_at=delivered,
                partner_code="P-1",
                display_name="Partner 1",
            )
        ]

        records = retrieval_service.retrieve_delivery_data(db)

        self.assertEqual(records[0]["sla_status"], "BREACHED")
        self.assertIsNone(records[0]["minutes_remaining"])
        self.assertEqual(records[0]["minutes_overdue"], 60)


if __name__ == "__main__":
    unittest.main()
