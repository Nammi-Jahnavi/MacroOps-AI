import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.routes.exceptions import router
from app.api.write_access import require_write_access
from app.db.session import get_db
from app.models.exception import ExceptionRecord


def create_client(db: object) -> TestClient:
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[require_write_access] = lambda: None
    return TestClient(app)


class ExceptionRouteTests(unittest.TestCase):
    def setUp(self):
        self.order_id = uuid4()
        self.delivery_id = uuid4()
        self.order = SimpleNamespace(id=self.order_id)
        self.delivery = SimpleNamespace(
            id=self.delivery_id,
            order_id=self.order_id,
        )

    def _success_db(self):
        db = Mock()

        def get(model, value):
            if model.__name__ == "Order":
                return self.order if value == self.order_id else None
            if model.__name__ == "Delivery":
                return self.delivery if value == self.delivery_id else None
            return None

        db.get.side_effect = get

        def refresh(record):
            if record.id is None:
                record.id = uuid4()

        db.refresh.side_effect = refresh
        return db

    def test_successful_creation_defaults_to_medium_severity(self):
        db = self._success_db()
        response = create_client(db).post(
            "/api/exceptions/",
            params={
                "order_id": str(self.order_id),
                "exception_type": "delivery delay",
                "description": "Delivery is delayed.",
            },
        )

        self.assertEqual(response.status_code, 200)
        record = db.add.call_args.args[0]
        self.assertIsInstance(record, ExceptionRecord)
        self.assertEqual(record.order_id, self.order_id)
        self.assertEqual(record.delivery_id, None)
        self.assertEqual(record.exception_type, "DELIVERY DELAY")
        self.assertEqual(record.severity, "MEDIUM")
        self.assertEqual(record.exception_status, "OPEN")
        db.commit.assert_called_once()

        body = response.json()
        self.assertEqual(body["order_id"], str(self.order_id))
        self.assertEqual(body["exception_type"], "DELIVERY DELAY")
        self.assertEqual(body["severity"], "MEDIUM")
        self.assertEqual(body["exception_status"], "OPEN")
        self.assertIn("exception_id", body)

    def test_each_accepted_severity_is_preserved(self):
        for severity in ("LOW", "MEDIUM", "HIGH", "CRITICAL"):
            with self.subTest(severity=severity):
                db = self._success_db()
                response = create_client(db).post(
                    "/api/exceptions/",
                    params={
                        "order_id": str(self.order_id),
                        "exception_type": "TRANSIT_DELAY",
                        "description": "Transit issue.",
                        "severity": severity,
                    },
                )
                self.assertEqual(response.status_code, 200)
                record = db.add.call_args.args[0]
                self.assertEqual(record.severity, severity)

    def test_invalid_severity_is_rejected_without_creation(self):
        db = self._success_db()
        response = create_client(db).post(
            "/api/exceptions/",
            params={
                "order_id": str(self.order_id),
                "exception_type": "TRANSIT_DELAY",
                "description": "Transit issue.",
                "severity": "UNKNOWN",
            },
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["detail"], "Invalid severity level")
        db.add.assert_not_called()
        db.commit.assert_not_called()

    def test_missing_order_is_rejected(self):
        db = Mock()
        db.get.return_value = None
        response = create_client(db).post(
            "/api/exceptions/",
            params={
                "order_id": str(uuid4()),
                "exception_type": "TRANSIT_DELAY",
                "description": "Transit issue.",
            },
        )
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["detail"], "Order not found")
        db.add.assert_not_called()

    def test_invalid_uuid_parameters_are_rejected_by_fastapi(self):
        db = Mock()
        client = create_client(db)

        order_response = client.post(
            "/api/exceptions/",
            params={
                "order_id": "not-a-uuid",
                "exception_type": "TRANSIT_DELAY",
                "description": "Transit issue.",
            },
        )
        delivery_response = client.post(
            "/api/exceptions/",
            params={
                "order_id": str(self.order_id),
                "delivery_id": "not-a-uuid",
                "exception_type": "TRANSIT_DELAY",
                "description": "Transit issue.",
            },
        )
        self.assertEqual(order_response.status_code, 422)
        self.assertEqual(delivery_response.status_code, 422)
        db.add.assert_not_called()

    def test_missing_delivery_is_rejected(self):
        db = Mock()
        db.get.side_effect = lambda model, value: (
            self.order if model.__name__ == "Order" else None
        )
        response = create_client(db).post(
            "/api/exceptions/",
            params={
                "order_id": str(self.order_id),
                "delivery_id": str(uuid4()),
                "exception_type": "TRANSIT_DELAY",
                "description": "Transit issue.",
            },
        )
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["detail"], "Delivery not found for this order")
        db.add.assert_not_called()

    def test_delivery_for_different_order_is_rejected(self):
        db = Mock()
        db.get.side_effect = lambda model, value: (
            self.order
            if model.__name__ == "Order"
            else SimpleNamespace(order_id=uuid4())
        )
        response = create_client(db).post(
            "/api/exceptions/",
            params={
                "order_id": str(self.order_id),
                "delivery_id": str(self.delivery_id),
                "exception_type": "TRANSIT_DELAY",
                "description": "Transit issue.",
            },
        )
        self.assertEqual(response.status_code, 404)
        db.add.assert_not_called()

    def test_optional_delivery_id_is_sent_and_preserved(self):
        db = self._success_db()
        response = create_client(db).post(
            "/api/exceptions/",
            params={
                "order_id": str(self.order_id),
                "delivery_id": str(self.delivery_id),
                "exception_type": "TRANSIT_DELAY",
                "description": "Transit issue.",
            },
        )
        self.assertEqual(response.status_code, 200)
        record = db.add.call_args.args[0]
        self.assertEqual(record.delivery_id, self.delivery_id)

    def test_missing_required_parameters_are_rejected_by_fastapi(self):
        db = Mock()
        client = create_client(db)
        response = client.post("/api/exceptions/")
        self.assertEqual(response.status_code, 422)
        db.add.assert_not_called()

    def test_status_update_route_remains_compatible(self):
        exception_id = uuid4()
        record = SimpleNamespace(
            id=exception_id,
            exception_status="OPEN",
            resolved_at=None,
        )
        db = Mock()
        db.get.return_value = record
        response = create_client(db).patch(
            f"/api/exceptions/{exception_id}/status",
            params={"status": "resolved"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(record.exception_status, "RESOLVED")
        self.assertIsInstance(record.resolved_at, datetime)
        db.commit.assert_called_once()

    def test_exception_listing_route_remains_compatible(self):
        db = Mock()
        record = SimpleNamespace(
            id=uuid4(),
            order_id=uuid4(),
            delivery_id=None,
            exception_type="TRANSIT_DELAY",
            severity="HIGH",
            description="Transit issue.",
            exception_status="OPEN",
            detected_at=datetime.now(timezone.utc),
            resolved_at=None,
        )
        db.scalars.return_value.all.return_value = [record]
        response = create_client(db).get("/api/exceptions/")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["total_exceptions"], 1)
        self.assertEqual(body["exceptions"][0]["exception_type"], "TRANSIT_DELAY")


if __name__ == "__main__":
    unittest.main()
