import unittest
from datetime import datetime, timedelta, timezone

from app.services.delivery_integrity import (
    DELIVERY_STATUSES,
    ORDER_STATUSES,
    PARTNER_AVAILABILITY_STATUSES,
    delivery_status_matches_completion,
    normalize_status,
    sla_timestamps_are_consistent,
)
from app.services.sla_service import calculate_validated_sla_status


class DeliveryIntegrityTests(unittest.TestCase):
    def setUp(self):
        self.order_created_at = datetime(2026, 12, 1, tzinfo=timezone.utc)
        self.promised_at = self.order_created_at + timedelta(days=2)
        self.delivery_created_at = self.order_created_at + timedelta(hours=1)
        self.assigned_at = self.delivery_created_at + timedelta(minutes=5)
        self.dispatched_at = self.assigned_at + timedelta(minutes=5)

    def test_status_normalization_accepts_only_known_values(self):
        self.assertEqual(normalize_status("in_transit", DELIVERY_STATUSES), "IN_TRANSIT")
        self.assertEqual(normalize_status("mystery", DELIVERY_STATUSES), "UNKNOWN")
        self.assertEqual(normalize_status("placed", ORDER_STATUSES), "PLACED")
        self.assertEqual(
            normalize_status("on_break", PARTNER_AVAILABILITY_STATUSES),
            "UNKNOWN",
        )

    def test_completion_status_must_agree_with_delivery_timestamp(self):
        delivered_at = self.dispatched_at + timedelta(hours=1)
        self.assertTrue(
            delivery_status_matches_completion("DELIVERED", delivered_at)
        )
        self.assertTrue(
            delivery_status_matches_completion("IN_TRANSIT", None)
        )
        self.assertFalse(
            delivery_status_matches_completion("DELIVERED", None)
        )
        self.assertFalse(
            delivery_status_matches_completion("IN_TRANSIT", delivered_at)
        )
        self.assertFalse(
            delivery_status_matches_completion("UNRECOGNIZED", None)
        )

    def test_sla_rejects_missing_or_contradictory_operational_evidence(self):
        delivered_at = self.dispatched_at + timedelta(hours=1)
        cases = (
            {
                "promised_delivery_at": None,
                "delivered_at": None,
                "order_created_at": self.order_created_at,
                "delivery_record_present": True,
                "delivery_status": "IN_TRANSIT",
                "delivery_created_at": self.delivery_created_at,
                "assigned_at": self.assigned_at,
                "dispatched_at": self.dispatched_at,
            },
            {
                "promised_delivery_at": self.promised_at,
                "delivered_at": None,
                "order_created_at": self.order_created_at,
                "delivery_record_present": True,
                "delivery_status": "DELIVERED",
                "delivery_created_at": self.delivery_created_at,
                "assigned_at": self.assigned_at,
                "dispatched_at": self.dispatched_at,
            },
            {
                "promised_delivery_at": self.promised_at,
                "delivered_at": delivered_at,
                "order_created_at": self.order_created_at,
                "delivery_record_present": True,
                "delivery_status": "DELIVERED",
                "delivery_created_at": self.delivery_created_at,
                "assigned_at": delivered_at,
                "dispatched_at": self.dispatched_at,
            },
        )
        for values in cases:
            with self.subTest(values=values):
                self.assertFalse(sla_timestamps_are_consistent(**values))
                result = calculate_validated_sla_status(
                    **values,
                    now=self.promised_at + timedelta(hours=1),
                )
                self.assertEqual(result["sla_status"], "UNKNOWN")
                self.assertIsNone(result["minutes_remaining"])
                self.assertIsNone(result["minutes_overdue"])

    def test_valid_delivered_and_undelivered_sla_calculations_remain_distinct(self):
        delivered_at = self.promised_at + timedelta(minutes=11)
        completed = calculate_validated_sla_status(
            promised_delivery_at=self.promised_at,
            delivered_at=delivered_at,
            order_created_at=self.order_created_at,
            delivery_record_present=True,
            delivery_status="DELIVERED",
            delivery_created_at=self.delivery_created_at,
            assigned_at=self.assigned_at,
            dispatched_at=self.dispatched_at,
        )
        current = calculate_validated_sla_status(
            promised_delivery_at=self.promised_at,
            delivered_at=None,
            now=self.promised_at + timedelta(minutes=11),
            order_created_at=self.order_created_at,
            delivery_record_present=True,
            delivery_status="IN_TRANSIT",
            delivery_created_at=self.delivery_created_at,
            assigned_at=self.assigned_at,
            dispatched_at=self.dispatched_at,
        )

        self.assertEqual(completed["sla_status"], "BREACHED")
        self.assertIsNone(completed["minutes_remaining"])
        self.assertEqual(current["sla_status"], "BREACHED")
        self.assertLess(current["minutes_remaining"], 0)


if __name__ == "__main__":
    unittest.main()
