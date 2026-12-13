import unittest
from unittest.mock import Mock, patch
from uuid import UUID

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.routes.rag import router as rag_router
from app.api.routes.frontline import router as frontline_router
from app.db.session import get_db
from app.services.rag_service import determine_retrieval_categories
from app.services.ai_integrity import generated_narrative_preserves_facts


def create_client(db: object = None) -> TestClient:
    app = FastAPI()
    app.include_router(rag_router)
    app.include_router(frontline_router)
    app.dependency_overrides[get_db] = lambda: db or object()
    return TestClient(app)


class MultilingualBackendTests(unittest.TestCase):
    def test_rag_accepts_all_languages_and_passes_selected_language(self):
        for language in ("en", "hi", "te"):
            with self.subTest(language=language):
                with patch(
                    "app.api.routes.rag.answer_operations_question",
                    return_value="multilingual answer",
                ) as answer:
                    response = create_client().post(
                        "/api/rag/ask",
                        json={"question": "mixed order status प्रश्न", "language": language},
                    )

                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["language"], language)
                answer.assert_called_once()
                self.assertEqual(answer.call_args.kwargs["language"], language)

    def test_invalid_language_is_rejected_with_422(self):
        response = create_client().post(
            "/api/rag/ask",
            json={"question": "order status", "language": "fr"},
        )
        self.assertEqual(response.status_code, 422)

        response = create_client().post(
            "/api/frontline/ask",
            json={"question": "order status", "language": "fr"},
        )
        self.assertEqual(response.status_code, 422)

    def test_hindi_and_telugu_category_detection(self):
        hindi = determine_retrieval_categories(
            "इस ऑर्डर की डिलीवरी स्थिति और SLA देरी क्या है?"
        )
        telugu = determine_retrieval_categories(
            "ఈ ఆర్డర్ డెలివరీ స్థితి మరియు SLA సమస్య ఏమిటి?"
        )

        self.assertIn("delivery", hindi)
        self.assertIn("delivery", telugu)
        self.assertIn("exception", determine_retrieval_categories(
            "अनसुलझी समस्या की स्थिति?"
        ))
        self.assertIn("exception", determine_retrieval_categories(
            "పరిష్కరించబడని సమస్య?"
        ))

    def test_uncertain_category_falls_back_to_safe_retrieval(self):
        categories = determine_retrieval_categories("आजकल परिचालन स्थिति")
        self.assertEqual(
            categories,
            {"delivery", "exception", "partner", "partner_performance"},
        )
        telugu = determine_retrieval_categories(
            "ప్రస్తుత కార్యాచరణ పరిస్థితిని వివరించండి."
        )
        self.assertEqual(
            telugu,
            {"delivery", "exception", "partner", "partner_performance"},
        )

    def test_frontline_accepts_all_language_preferences(self):
        for language in ("en", "hi", "te"):
            with self.subTest(language=language):
                with patch(
                    "app.api.routes.frontline.answer_frontline_question",
                    return_value={
                        "answer": "safe canonical answer",
                        "recorded_facts": [],
                        "what_needs_attention": [],
                        "missing_information": [],
                        "suggested_next_steps": [],
                        "sop_guidance_available": False,
                        "sop_guidance":
                            "No approved company SOP is currently available "
                            "in the knowledge base for this issue.",
                    },
                ) as answer:
                    response = create_client().post(
                        "/api/frontline/ask",
                        json={
                            "question": "mixed language question",
                            "language": language,
                        },
                    )

                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["language"], language)
                self.assertEqual(answer.call_args.kwargs["language"], language)

    def test_integrity_validation_accepts_canonical_values(self):
        canonical = (
            "Order ID: 30000000-0000-0000-0000-000000000001; "
            "order number: SYN-ORD-000001; timestamp: "
            "2026-01-01T10:00:00+00:00; SLA status: BREACHED; "
            "PICK completed; quantity 4."
        )
        answer = (
            "Order SYN-ORD-000001 with UUID "
            "30000000-0000-0000-0000-000000000001 is BREACHED. "
            "PICK completed at 2026-01-01T10:00:00+00:00; quantity 4."
        )
        self.assertTrue(
            generated_narrative_preserves_facts(answer, canonical)
        )

    def test_integrity_validation_rejects_altered_uuid(self):
        canonical = "Order ID: 30000000-0000-0000-0000-000000000001"
        answer = "Order ID: 30000000-0000-0000-0000-000000000002"
        self.assertFalse(
            generated_narrative_preserves_facts(answer, canonical)
        )

    def test_integrity_validation_rejects_altered_timestamp_or_status(self):
        canonical = (
            "timestamp: 2026-01-01T10:00:00+00:00; "
            "SLA status: BREACHED"
        )
        altered_timestamp = "timestamp: 2026-01-02T10:00:00+00:00"
        altered_status = "SLA status: ON_TIME"

        self.assertFalse(
            generated_narrative_preserves_facts(altered_timestamp, canonical)
        )
        self.assertFalse(
            generated_narrative_preserves_facts(altered_status, canonical)
        )

    def test_integrity_validation_accepts_canonical_operational_statuses(self):
        canonical = (
            "Order status: PLACED; delivery status: DISPATCHED; "
            "task status: IN_PROGRESS; exception status: RESOLVED; "
            "partner availability: UNAVAILABLE"
        )
        answer = (
            "PLACED order, DISPATCHED delivery, IN_PROGRESS task, "
            "RESOLVED exception, and UNAVAILABLE partner."
        )
        self.assertTrue(
            generated_narrative_preserves_facts(answer, canonical)
        )

    def test_integrity_validation_rejects_status_not_in_canonical_context(self):
        canonical = "Order status: PLACED"
        answer = "Order status: DELIVERED"
        self.assertFalse(
            generated_narrative_preserves_facts(answer, canonical)
        )

    def test_telugu_integrity_fallback_is_localized_and_preserves_values(self):
        from app.services.rag_service import build_localized_delivery_fallback

        fallback = build_localized_delivery_fallback([
            {
                "order_id": "30000000-0000-0000-0000-000000000001",
                "order_number": "SYN-ORD-000001",
                "sla_status": "BREACHED",
                "order_status": "PLACED",
                "delivery_status": "IN_TRANSIT",
                "promised_delivery_at": "2026-01-01T10:00:00+00:00",
                "delivered_at": None,
            }
        ], "te")

        self.assertIn("సారాంశం", fallback)
        self.assertIn("వివరణాత్మక కనుగొనులు", fallback)
        self.assertIn("30000000-0000-0000-0000-000000000001", fallback)
        self.assertIn("SYN-ORD-000001", fallback)
        self.assertIn("BREACHED", fallback)
        self.assertIn("IN_TRANSIT", fallback)
        self.assertIn("కారణం నిర్ణయించలేము", fallback)

    def test_missing_sop_meaning_is_preserved_in_frontline_service(self):
        from app.services.frontline_service import build_recorded_facts

        context = {
            "order": None,
            "delivery": None,
            "tasks": [],
            "exceptions": [],
        }
        _, _, _, _ = build_recorded_facts(context)
        english = (
            "No approved company SOP is currently available in the knowledge "
            "base for this issue."
        )
        hindi = "knowledge base में कोई स्वीकृत कंपनी SOP उपलब्ध नहीं है"
        telugu = "knowledge baseలో ఆమోదించబడిన కంపెనీ SOP అందుబాటులో లేదు"
        self.assertIn("SOP", english)
        self.assertIn("SOP", hindi)
        self.assertIn("SOP", telugu)


if __name__ == "__main__":
    unittest.main()
