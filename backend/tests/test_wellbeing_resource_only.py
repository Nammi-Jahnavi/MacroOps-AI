import unittest
from datetime import datetime, timezone
from unittest.mock import Mock, patch
from uuid import UUID

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.routes.partner_wellbeing import router
from app.db.session import get_db
from app.models.partner_wellbeing import (
    WellbeingResource,
)


def create_client(db: object) -> TestClient:
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = lambda: db
    return TestClient(app)


class WellbeingResourceOnlyTests(unittest.TestCase):
    def setUp(self):
        self.resource_id = UUID("10000000-0000-0000-0000-000000000001")
        self.resource = WellbeingResource(
            id=self.resource_id,
            title="Simple Breathing",
            description="A safe breathing exercise.",
            category="BREATHING",
            content="Pause if safe and breathe slowly.",
            estimated_reading_time=2,
            is_active=True,
            created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        )

    def test_resource_list_get_endpoint_still_works(self):
        db = Mock()
        db.scalars.return_value.all.return_value = [self.resource]

        response = create_client(db).get("/api/wellbeing/resources/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["total_resources"], 1)
        self.assertEqual(
            response.json()["resources"][0]["resource_id"],
            str(self.resource_id),
        )
        db.add.assert_not_called()
        db.commit.assert_not_called()

    def test_resource_detail_get_endpoint_still_works(self):
        db = Mock()
        db.get.return_value = self.resource

        response = create_client(db).get(
            f"/api/wellbeing/resources/{self.resource_id}",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["resource_id"], str(self.resource_id))
        db.add.assert_not_called()
        db.commit.assert_not_called()

    def test_check_in_post_endpoint_is_not_registered(self):
        db = Mock()
        app_client = create_client(db)

        response = app_client.post(
            "/api/wellbeing/check-ins/",
            json={
                "partner_id": "20000000-0000-0000-0000-000000000002",
                "mood": "LOW",
                "stress_level": 4,
                "personal_note": "private test note",
            },
        )

        self.assertEqual(response.status_code, 404)
        db.add.assert_not_called()
        db.commit.assert_not_called()
        db.refresh.assert_not_called()
        with patch(
            "app.api.routes.partner_wellbeing.generate_wellbeing_guidance",
            create=True,
        ) as guidance:
            guidance.assert_not_called()

    def test_check_in_route_is_absent_from_openapi(self):
        app = FastAPI()
        app.include_router(router)
        openapi = app.openapi()

        self.assertNotIn("/api/wellbeing/check-ins/", openapi["paths"])

    def test_wellbeing_guidance_service_never_sends_personal_notes(self):
        from app.services.wellbeing_service import generate_wellbeing_guidance

        with patch(
            "app.services.gemini_service.generate_response",
        ) as generate_response:
            guidance = generate_wellbeing_guidance(
                mood="LOW",
                stress_level=4,
                personal_note="private test note",
            )

        generate_response.assert_not_called()
        self.assertIsInstance(guidance, str)
        self.assertTrue(guidance)


if __name__ == "__main__":
    unittest.main()
