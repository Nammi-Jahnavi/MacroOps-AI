import copy
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.routes.delivery_management import router
from app.db.session import get_db
from app.services.delivery_management_service import (
    get_delivery_management_overview,
)
from app.agents.contracts import ToolId
from app.agents.tool_registry import (
    MalformedToolResponseError,
    _validate_service_response,
)


class DeliveryManagementServiceTests(unittest.TestCase):
    def test_pending_delivery_is_not_counted_as_active_workload(self):
        now = datetime.now(timezone.utc)
        rider_id = uuid4()
        row = SimpleNamespace(
            id=uuid4(),
            order_id=uuid4(),
            delivery_partner_id=rider_id,
            delivery_status="PENDING",
            assigned_at=None,
            dispatched_at=None,
            delivered_at=None,
            delivery_created_at=now - timedelta(days=1),
            order_number="ORD-PENDING",
            order_status="PENDING",
            order_created_at=now - timedelta(days=2),
            promised_delivery_at=now + timedelta(hours=2),
            partner_code="R-1",
            display_name="Rider One",
        )
        db = SimpleNamespace(
            execute=lambda query: SimpleNamespace(all=lambda: [row])
        )
        partners = [
            {
                "partner_code": "R-1",
                "partner_name": "Rider One",
                "availability_status": "AVAILABLE",
                "total_deliveries": 1,
                "active_deliveries": 0,
                "completed_deliveries": 0,
            }
        ]

        with patch(
            "app.services.delivery_management_service.retrieve_delivery_partner_data",
            return_value=partners,
        ):
            result = get_delivery_management_overview(db)

        self.assertEqual(result["summary"]["active_deliveries"], 0)
        self.assertEqual(result["summary"]["assigned_active_deliveries"], 0)

    def test_overview_uses_stored_availability_and_sla_timestamps(self):
        now = datetime.now(timezone.utc)
        rider_id = uuid4()
        rows = [
            SimpleNamespace(
                id=uuid4(),
                order_id=uuid4(),
                delivery_partner_id=rider_id,
                delivery_status="IN_TRANSIT",
                assigned_at=now - timedelta(hours=1),
                dispatched_at=now - timedelta(minutes=45),
                delivered_at=None,
                delivery_created_at=now - timedelta(hours=2),
                order_number="ORD-LATE",
                order_status="IN_TRANSIT",
                order_created_at=now - timedelta(days=1),
                promised_delivery_at=now - timedelta(minutes=10),
                partner_code="R-1",
                display_name="Rider One",
            ),
            SimpleNamespace(
                id=uuid4(),
                order_id=uuid4(),
                delivery_partner_id=None,
                delivery_status="ASSIGNED",
                assigned_at=now,
                dispatched_at=None,
                delivered_at=None,
                delivery_created_at=now - timedelta(minutes=5),
                order_number="ORD-RISK",
                order_status="IN_TRANSIT",
                order_created_at=now - timedelta(days=1),
                promised_delivery_at=now + timedelta(minutes=30),
                partner_code=None,
                display_name=None,
            ),
            SimpleNamespace(
                id=uuid4(),
                order_id=uuid4(),
                delivery_partner_id=rider_id,
                delivery_status="DELIVERED",
                assigned_at=now - timedelta(hours=2),
                dispatched_at=now - timedelta(hours=1),
                delivered_at=now - timedelta(minutes=5),
                delivery_created_at=now - timedelta(hours=3),
                order_number="ORD-COMPLETE-LATE",
                order_status="DELIVERED",
                order_created_at=now - timedelta(days=1),
                promised_delivery_at=now - timedelta(minutes=15),
                partner_code="R-1",
                display_name="Rider One",
            ),
        ]
        partners = [
            {
                "partner_code": "R-1",
                "partner_name": "Rider One",
                "availability_status": "AVAILABLE",
                "total_deliveries": 2,
                "active_deliveries": 1,
                "completed_deliveries": 1,
            },
            {
                "partner_code": "R-2",
                "partner_name": "Rider Two",
                "availability_status": "BUSY",
                "total_deliveries": 0,
                "active_deliveries": 0,
                "completed_deliveries": 0,
            },
        ]
        db = SimpleNamespace(
            execute=lambda query: SimpleNamespace(all=lambda: rows)
        )

        with patch(
            "app.services.delivery_management_service.retrieve_delivery_partner_data",
            return_value=partners,
        ):
            result = get_delivery_management_overview(db)

        self.assertEqual(
            result["summary"],
            {
                "total_riders": 2,
                "available_riders": 1,
                "total_deliveries": 3,
                "active_deliveries": 2,
                "completed_deliveries": 1,
                "on_time_completed_deliveries": 0,
                "sla_breached_deliveries": 2,
                "late_completed_deliveries": 1,
                "currently_overdue_deliveries": 1,
                "approaching_deadline_deliveries": 1,
                "unknown_delivery_status_deliveries": 0,
                "unknown_sla_status_deliveries": 0,
                "unassigned_active_deliveries": 1,
                "assigned_active_deliveries": 1,
                "missing_or_unmatched_partner_active_deliveries": 0,
            },
        )
        self.assertEqual(
            [delivery["sla_status"] for delivery in result["deliveries"]],
            ["BREACHED", "AT_RISK", "BREACHED"],
        )
        self.assertEqual(
            result["operational_insights"][0]["order_numbers"],
            ["ORD-LATE", "ORD-COMPLETE-LATE"],
        )
        self.assertTrue(any(
            "not real-time availability" in limitation
            for limitation in result["data_limitations"]
        ))
        self.assertTrue(any(
            "not source-data freshness" in limitation
            for limitation in result["data_limitations"]
        ))
        self.assertEqual(len(result["data_limitations"]), 2)
        self.assertEqual(
            result["pagination"],
            {
                "offset": 0,
                "limit": 50,
                "total_records": 3,
                "has_more": False,
            },
        )

        with patch(
            "app.services.delivery_management_service.retrieve_delivery_partner_data",
            return_value=partners,
        ):
            page = get_delivery_management_overview(
                db,
                offset=1,
                limit=1,
            )

        self.assertEqual(len(page["deliveries"]), 1)
        self.assertEqual(page["deliveries"][0]["order_number"], "ORD-RISK")
        self.assertEqual(
            page["pagination"],
            {
                "offset": 1,
                "limit": 1,
                "total_records": 3,
                "has_more": True,
            },
        )

    def test_unknown_status_and_terminal_timestamp_conflicts_are_retained_but_unclassified(self):
        now = datetime.now(timezone.utc)
        rows = [
            SimpleNamespace(
                id=uuid4(),
                order_id=uuid4(),
                delivery_partner_id=None,
                delivery_status="UNRECOGNIZED",
                assigned_at=None,
                dispatched_at=None,
                delivered_at=None,
                delivery_created_at=now - timedelta(hours=1),
                order_number="ORD-UNKNOWN",
                order_status="PLACED",
                order_created_at=now - timedelta(days=1),
                promised_delivery_at=now + timedelta(hours=1),
                partner_code=None,
                display_name=None,
            ),
            SimpleNamespace(
                id=uuid4(),
                order_id=uuid4(),
                delivery_partner_id=None,
                delivery_status="DELIVERED",
                assigned_at=None,
                dispatched_at=None,
                delivered_at=None,
                delivery_created_at=now - timedelta(hours=1),
                order_number="ORD-INCONSISTENT",
                order_status="DELIVERED",
                order_created_at=now - timedelta(days=1),
                promised_delivery_at=now + timedelta(hours=1),
                partner_code=None,
                display_name=None,
            ),
        ]
        db = SimpleNamespace(
            execute=lambda query: SimpleNamespace(all=lambda: rows)
        )

        with patch(
            "app.services.delivery_management_service.retrieve_delivery_partner_data",
            return_value=[],
        ):
            result = get_delivery_management_overview(db)

        self.assertEqual(result["summary"]["total_deliveries"], 2)
        self.assertEqual(result["summary"]["active_deliveries"], 0)
        self.assertEqual(result["summary"]["completed_deliveries"], 0)
        self.assertEqual(result["summary"]["sla_breached_deliveries"], 0)
        self.assertEqual(
            [delivery["delivery_status"] for delivery in result["deliveries"]],
            ["UNKNOWN", "DELIVERED"],
        )
        self.assertEqual(
            [delivery["sla_status"] for delivery in result["deliveries"]],
            ["UNKNOWN", "UNKNOWN"],
        )
        self.assertEqual(
            result["summary"]["unknown_delivery_status_deliveries"],
            1,
        )
        self.assertEqual(
            result["summary"]["unknown_sla_status_deliveries"],
            2,
        )
        self.assertEqual(
            result["summary"]["on_time_completed_deliveries"],
            0,
        )

    def test_duplicate_delivery_records_are_indexed_across_the_complete_result(self):
        now = datetime.now(timezone.utc)
        rider_id = uuid4()
        rows = [
            SimpleNamespace(
                id=uuid4(),
                order_id=uuid4(),
                delivery_partner_id=rider_id,
                delivery_status="DISPATCHED",
                assigned_at=now - timedelta(hours=2),
                dispatched_at=now - timedelta(hours=1),
                delivered_at=None,
                delivery_created_at=now - timedelta(hours=3),
                order_number="ORD-DUPLICATE",
                order_status="IN_TRANSIT",
                order_created_at=now - timedelta(days=1),
                promised_delivery_at=now + timedelta(hours=1),
                partner_code="R-1",
                display_name="Rider One",
            ),
            SimpleNamespace(
                id=uuid4(),
                order_id=uuid4(),
                delivery_partner_id=rider_id,
                delivery_status="IN_TRANSIT",
                assigned_at=now - timedelta(minutes=45),
                dispatched_at=now - timedelta(minutes=30),
                delivered_at=None,
                delivery_created_at=now - timedelta(hours=1),
                order_number="ORD-DUPLICATE",
                order_status="IN_TRANSIT",
                order_created_at=now - timedelta(days=1),
                promised_delivery_at=now + timedelta(hours=1),
                partner_code="R-1",
                display_name="Rider One",
            ),
        ]
        db = SimpleNamespace(
            execute=lambda query: SimpleNamespace(all=lambda: rows)
        )

        with patch(
            "app.services.delivery_management_service.retrieve_delivery_partner_data",
            return_value=[],
        ):
            page = get_delivery_management_overview(db, offset=0, limit=1)
            all_records = get_delivery_management_overview(
                db,
                offset=0,
                limit=50,
            )
        self.assertEqual(
            [
                (
                    record["order_delivery_record_index"],
                    record["order_delivery_record_count"],
                    record["multiple_delivery_records"],
                )
                for record in all_records["deliveries"]
            ],
            [(1, 2, True), (2, 2, True)],
        )
        self.assertEqual(page["pagination"]["total_records"], 2)

    def test_delivery_response_validation_accepts_p2_6_1_metadata(self):
        response = {
            "generated_at": "2026-12-12T12:00:00+00:00",
            "summary": {
                "total_riders": 0,
                "available_riders": 0,
                "total_deliveries": 1,
                "active_deliveries": 0,
                "completed_deliveries": 0,
                "on_time_completed_deliveries": 0,
                "sla_breached_deliveries": 0,
                "late_completed_deliveries": 0,
                "currently_overdue_deliveries": 0,
                "approaching_deadline_deliveries": 0,
                "unknown_delivery_status_deliveries": 0,
                "unknown_sla_status_deliveries": 0,
                "unassigned_active_deliveries": 0,
                "assigned_active_deliveries": 0,
                "missing_or_unmatched_partner_active_deliveries": 0,
            },
            "partners": [],
            "deliveries": [
                {
                    "delivery_id": "40000000-0000-0000-0000-000000000001",
                    "order_id": "30000000-0000-0000-0000-000000000001",
                    "order_number": "ORD-1",
                    "order_status": "PLACED",
                    "delivery_status": "PENDING",
                    "partner_code": None,
                    "partner_name": None,
                    "partner_assigned": False,
                    "assigned_at": None,
                    "dispatched_at": None,
                    "delivered_at": None,
                    "promised_delivery_at": "2026-12-12T13:00:00+00:00",
                    "sla_status": "ON_TIME",
                    "minutes_remaining": 60,
                    "minutes_overdue": 0,
                    "order_delivery_record_count": 2,
                    "order_delivery_record_index": 1,
                    "multiple_delivery_records": True,
                }
            ],
            "pagination": {
                "offset": 0,
                "limit": 50,
                "total_records": 1,
                "has_more": False,
            },
            "operational_insights": [
                {"type": "sla_breached", "count": 0, "order_numbers": []},
                {
                    "type": "approaching_deadline",
                    "count": 0,
                    "order_numbers": [],
                },
                {
                    "type": "unassigned_active",
                    "count": 0,
                    "order_numbers": [],
                },
            ],
            "data_limitations": [
                "Rider availability is stored status.",
                "Live location and delay causes are unavailable.",
            ],
        }

        _validate_service_response(ToolId.DELIVERY_OVERVIEW, response)

        invalid_cases = []
        invalid_count = copy.deepcopy(response)
        invalid_count["deliveries"][0]["order_delivery_record_count"] = 0
        invalid_cases.append(invalid_count)

        invalid_index = copy.deepcopy(response)
        invalid_index["deliveries"][0]["order_delivery_record_index"] = 3
        invalid_cases.append(invalid_index)

        invalid_indicator = copy.deepcopy(response)
        invalid_indicator["deliveries"][0]["multiple_delivery_records"] = False
        invalid_cases.append(invalid_indicator)

        invalid_unknown_field = copy.deepcopy(response)
        invalid_unknown_field["deliveries"][0]["unexpected_field"] = "reject"
        invalid_cases.append(invalid_unknown_field)

        invalid_unknown_summary = copy.deepcopy(response)
        invalid_unknown_summary["summary"]["unexpected_summary_field"] = 999
        invalid_cases.append(invalid_unknown_summary)

        for invalid in invalid_cases:
            with self.subTest(invalid=invalid):
                with self.assertRaises(MalformedToolResponseError):
                    _validate_service_response(
                        ToolId.DELIVERY_OVERVIEW,
                        invalid,
                    )

    def test_assigned_delivery_without_matching_partner_remains_counted_and_is_disclosed(self):
        now = datetime.now(timezone.utc)
        row = SimpleNamespace(
            id=uuid4(),
            order_id=uuid4(),
            delivery_partner_id=uuid4(),
            delivery_status="IN_TRANSIT",
            assigned_at=now - timedelta(minutes=30),
            dispatched_at=now - timedelta(minutes=20),
            delivered_at=None,
            delivery_created_at=now - timedelta(hours=1),
            order_number="ORD-MISSING-PARTNER",
            order_status="IN_TRANSIT",
            order_created_at=now - timedelta(days=1),
            promised_delivery_at=now + timedelta(hours=1),
            partner_code=None,
            display_name=None,
        )
        db = SimpleNamespace(
            execute=lambda query: SimpleNamespace(all=lambda: [row])
        )

        with patch(
            "app.services.delivery_management_service.retrieve_delivery_partner_data",
            return_value=[],
        ):
            result = get_delivery_management_overview(db)

        self.assertEqual(result["summary"]["active_deliveries"], 1)
        self.assertEqual(result["summary"]["assigned_active_deliveries"], 1)
        self.assertEqual(
            result["summary"]["unassigned_active_deliveries"],
            0,
        )
        self.assertEqual(
            result["summary"]["missing_or_unmatched_partner_active_deliveries"],
            1,
        )
        self.assertTrue(any(
            "cannot be attributed to a listed partner" in limitation
            for limitation in result["data_limitations"]
        ))

    def test_overview_route_is_read_only_get(self):
        app = FastAPI()
        app.include_router(router)
        db = object()
        app.dependency_overrides[get_db] = lambda: db

        with patch(
            "app.api.routes.delivery_management.get_delivery_management_overview",
            return_value={
                "summary": {},
                "partners": [],
                "deliveries": [],
                "pagination": {"offset": 0, "limit": 50, "total_records": 0, "has_more": False},
            },
        ) as service:
            response = TestClient(app).get(
                "/api/delivery-management/overview?offset=25&limit=10"
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["deliveries"], [])
        service.assert_called_once_with(
            db,
            offset=25,
            limit=10,
        )


if __name__ == "__main__":
    unittest.main()
