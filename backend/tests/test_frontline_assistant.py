import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import UUID

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.routes.frontline import router
from app.db.session import get_db
from app.services.frontline_service import (
    FrontlineNotFoundError,
    FrontlineRetrievalError,
    answer_frontline_question,
    retrieve_frontline_context,
)
from app.services.gemini_service import GeminiServiceError


def create_client(db: object = None) -> TestClient:
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = lambda: db or object()
    return TestClient(app)


class FrontlineAssistantTests(unittest.TestCase):
    def setUp(self):
        self.order_id = UUID("30000000-0000-0000-0000-000000000001")
        self.exception_id = UUID("30000000-0000-0000-0000-000000000002")
        self.order = SimpleNamespace(
            id=self.order_id,
            order_number="ORD-FRONT-1",
            order_status="IN_PROGRESS",
            created_at=datetime.now(timezone.utc) - timedelta(hours=4),
            promised_delivery_at=datetime.now(timezone.utc) + timedelta(hours=2),
        )
        self.delivery = SimpleNamespace(
            delivery_status="IN_TRANSIT",
            created_at=datetime.now(timezone.utc) - timedelta(hours=3),
            assigned_at=datetime.now(timezone.utc) - timedelta(hours=2),
            dispatched_at=datetime.now(timezone.utc) - timedelta(hours=1),
            delivered_at=None,
        )
        self.pick = SimpleNamespace(
            id=UUID("30000000-0000-0000-0000-000000000003"),
            task_type="PICK",
            task_status="COMPLETED",
            started_at=datetime.now(timezone.utc) - timedelta(hours=3),
            completed_at=datetime.now(timezone.utc) - timedelta(hours=2),
            created_at=datetime.now(timezone.utc) - timedelta(hours=4),
        )
        self.pack = SimpleNamespace(
            id=UUID("30000000-0000-0000-0000-000000000004"),
            task_type="PACK",
            task_status="IN_PROGRESS",
            started_at=datetime.now(timezone.utc) - timedelta(hours=1),
            completed_at=None,
            created_at=datetime.now(timezone.utc) - timedelta(hours=1),
        )
        self.exception = SimpleNamespace(
            id=self.exception_id,
            order_id=self.order_id,
            exception_type="TRANSIT_DELAY",
            severity="HIGH",
            description="The delivery is still in transit.",
            exception_status="OPEN",
            detected_at=datetime.now(timezone.utc),
        )

    def test_valid_order_question_retrieves_recorded_facts(self):
        db = Mock()
        db.get.side_effect = lambda model, value: (
            self.order if model.__name__ == "Order" else self.delivery
            if model.__name__ == "Delivery" else None
        )
        execute_result = Mock()
        execute_result.scalars.return_value.all.side_effect = [
            [self.delivery],
            [self.pick, self.pack],
            [self.exception],
        ]
        db.execute.return_value = execute_result

        with patch(
            "app.services.frontline_service.generate_response",
            return_value="Recorded Operational Facts\nTest",
        ):
            result = answer_frontline_question(
                question="What is the status of this order?",
                order_id=self.order_id,
                order_number=None,
                exception_id=None,
                db=db,
            )

        self.assertIn("Order ID", "\n".join(result["recorded_facts"]))
        self.assertIn("PICK", "\n".join(result["recorded_facts"]))
        self.assertFalse(result["sop_guidance_available"])
        db.add.assert_not_called()
        db.commit.assert_not_called()

    def test_multiple_deliveries_for_one_order_fail_explicitly(self):
        db = Mock()
        db.get.return_value = self.order
        execute_result = Mock()
        execute_result.scalars.return_value.all.return_value = [
            self.delivery,
            self.delivery,
        ]
        db.execute.return_value = execute_result

        with self.assertRaisesRegex(
            FrontlineRetrievalError,
            "Multiple delivery records",
        ):
            retrieve_frontline_context(
                db,
                order_id=self.order_id,
                order_number=None,
                exception_id=None,
            )

    def test_valid_exception_question_retrieves_exception(self):
        db = Mock()
        db.get.side_effect = lambda model, value: (
            self.exception if model.__name__ == "ExceptionRecord"
            else self.order
            if model.__name__ == "Order"
            else None
        )
        execute_result = Mock()
        execute_result.scalars.return_value.all.side_effect = [
            [self.delivery],
            [self.pick, self.pack],
            [self.exception],
        ]
        db.execute.return_value = execute_result

        with patch(
            "app.services.frontline_service.generate_response",
            return_value="Recorded Operational Facts\nException details",
        ):
            result = answer_frontline_question(
                question="What needs attention?",
                order_id=None,
                order_number=None,
                exception_id=self.exception_id,
                db=db,
            )

        facts = "\n".join(result["recorded_facts"])
        self.assertIn(str(self.exception_id), facts)
        self.assertIn("TRANSIT_DELAY", facts)

    def test_missing_order_reference_returns_not_found(self):
        db = Mock()
        db.get.return_value = None

        with self.assertRaises(FrontlineNotFoundError):
            answer_frontline_question(
                question="Show this order",
                order_id=self.order_id,
                order_number=None,
                exception_id=None,
                db=db,
            )

    def test_invalid_order_number_returns_not_found(self):
        db = Mock()
        db.scalar.return_value = None

        with self.assertRaises(FrontlineNotFoundError):
            answer_frontline_question(
                question="Show this order",
                order_id=None,
                order_number="NOT-A-REAL-ORDER",
                exception_id=None,
                db=db,
            )

    def test_missing_exception_reference_returns_not_found(self):
        db = Mock()
        db.get.return_value = None

        with self.assertRaises(FrontlineNotFoundError):
            answer_frontline_question(
                question="Show this exception",
                order_id=None,
                order_number=None,
                exception_id=self.exception_id,
                db=db,
            )

    def test_exception_and_order_mismatch_returns_not_found(self):
        db = Mock()
        other_order = SimpleNamespace(
            id=UUID("30000000-0000-0000-0000-000000000099"),
            order_number="OTHER",
            order_status="PLACED",
            promised_delivery_at=None,
        )
        db.get.side_effect = lambda model, value: (
            self.exception if model.__name__ == "ExceptionRecord"
            else other_order if model.__name__ == "Order"
            else None
        )

        with self.assertRaises(FrontlineNotFoundError):
            answer_frontline_question(
                question="Show mismatched context",
                order_id=other_order.id,
                order_number=None,
                exception_id=self.exception_id,
                db=db,
            )

    def test_missing_sop_is_explicitly_reported(self):
        db = Mock()
        db.get.return_value = self.order
        execute_result = Mock()
        execute_result.scalars.return_value.all.side_effect = [
            [self.delivery],
            [],
            [],
        ]
        db.execute.return_value = execute_result

        with patch(
            "app.services.frontline_service.generate_response",
            return_value="SOP Guidance Availability",
        ):
            result = answer_frontline_question(
                question="How should I resolve this?",
                order_id=self.order_id,
                order_number=None,
                exception_id=None,
                db=db,
            )

        self.assertFalse(result["sop_guidance_available"])
        self.assertIn(
            "No approved company SOP is currently available",
            result["sop_guidance"],
        )

    def test_missing_task_information_is_reported(self):
        db = Mock()
        db.get.return_value = self.order
        execute_result = Mock()
        execute_result.scalars.return_value.all.side_effect = [
            [self.delivery],
            [],
            [],
        ]
        db.execute.return_value = execute_result

        with patch(
            "app.services.frontline_service.generate_response",
            return_value="Missing Information",
        ):
            result = answer_frontline_question(
                question="What tasks exist?",
                order_id=self.order_id,
                order_number=None,
                exception_id=None,
                db=db,
            )

        self.assertTrue(
            any("PICK/PACK" in item for item in result["missing_information"])
        )

    def test_hindi_response_localizes_facts_attention_and_next_steps(self):
        context = {
            "order": self.order,
            "delivery": self.delivery,
            "tasks": [self.pick, self.pack],
            "exceptions": [self.exception],
        }
        with (
            patch(
                "app.services.frontline_service.retrieve_frontline_context",
                return_value=context,
            ),
            patch(
                "app.services.frontline_service.generate_response",
            ) as generate_response,
        ):
            result = answer_frontline_question(
                question="इस ऑर्डर की स्थिति क्या है?",
                language="hi",
                order_id=self.order_id,
                order_number=None,
                exception_id=None,
                db=Mock(),
            )

        answer = result["answer"]
        self.assertIn("ऑर्डर स्थिति: IN_PROGRESS", answer)
        self.assertIn("डिलीवरी स्थिति: IN_TRANSIT", answer)
        self.assertIn("PACK कार्य की स्थिति COMPLETED के रूप में दर्ज नहीं है।", answer)
        self.assertIn("अपवाद", answer)
        self.assertIn("संबंधित संचालन रिकॉर्ड के साथ जुड़े अपवाद का विवरण", answer)
        self.assertIn(str(self.order_id), answer)
        self.assertIn(self.order.order_number, answer)
        self.assertIn(self.order.promised_delivery_at.isoformat(), answer)
        self.assertIn(self.exception.description, answer)
        self.assertNotIn("The order", answer)
        self.assertNotIn("Review the linked exception", answer)
        self.assertNotIn("knowledge base", answer)
        self.assertIn("ज्ञान आधार", result["sop_guidance"])
        self.assertIn("ऑर्डर स्थिति:", result["recorded_facts"][0])
        self.assertTrue(result["what_needs_attention"])
        self.assertTrue(result["suggested_next_steps"])
        generate_response.assert_not_called()

    def test_unknown_root_cause_is_not_inferred(self):
        db = Mock()
        db.get.return_value = self.order
        execute_result = Mock()
        execute_result.scalars.return_value.all.side_effect = [
            [self.delivery],
            [self.pick],
            [self.exception],
        ]
        db.execute.return_value = execute_result

        with patch(
            "app.services.frontline_service.generate_response",
            return_value="No root cause is available.",
        ) as generate:
            result = answer_frontline_question(
                question="Why did this fail?",
                order_id=self.order_id,
                order_number=None,
                exception_id=None,
                db=db,
            )

        generate.assert_called_once()
        self.assertEqual(result["recorded_facts"][0].split(";")[0], f"Order ID: {self.order_id}")

    def test_gemini_provider_failure_is_returned_by_route(self):
        with patch(
            "app.api.routes.frontline.answer_frontline_question",
            side_effect=GeminiServiceError("provider unavailable"),
        ):
            response = create_client(Mock()).post(
                "/api/frontline/ask",
                json={"question": "What is the status?", "order_id": str(self.order_id)},
            )

        self.assertEqual(response.status_code, 502)
        self.assertEqual(
            response.json()["detail"],
            "AI response generation failed.",
        )

    def test_database_retrieval_failure_is_returned_by_route(self):
        with patch(
            "app.api.routes.frontline.answer_frontline_question",
            side_effect=FrontlineRetrievalError("database unavailable"),
        ):
            response = create_client(Mock()).post(
                "/api/frontline/ask",
                json={"question": "What is the status?", "order_id": str(self.order_id)},
            )

        self.assertEqual(response.status_code, 503)

    def test_valid_route_does_not_mutate_database(self):
        db = Mock()
        with patch(
            "app.api.routes.frontline.answer_frontline_question",
            return_value={
                "answer": "Recorded Operational Facts",
                "recorded_facts": ["No operational action was performed."],
                "what_needs_attention": [],
                "missing_information": [],
                "suggested_next_steps": [],
                "sop_guidance_available": False,
                "sop_guidance": "No approved company SOP is currently available in the knowledge base for this issue.",
            },
        ):
            response = create_client(db).post(
                "/api/frontline/ask",
                json={"question": "Check this order", "order_id": str(self.order_id)},
            )

        self.assertEqual(response.status_code, 200)
        db.add.assert_not_called()
        db.commit.assert_not_called()
        db.delete.assert_not_called()
        db.execute.assert_not_called()


if __name__ == "__main__":
    unittest.main()
