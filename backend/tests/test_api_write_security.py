import unittest
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.api.write_access import require_write_access
from app.db.session import get_db
from app.main import app


_ORDER_ID = "10000000-0000-0000-0000-000000000001"
_PARTNER_ID = "20000000-0000-0000-0000-000000000002"
_RESOURCE_ID = "30000000-0000-0000-0000-000000000003"
_PROGRESS_ID = "40000000-0000-0000-0000-000000000004"
_SCENARIO_ID = "50000000-0000-0000-0000-000000000005"
_EXCEPTION_ID = "60000000-0000-0000-0000-000000000006"
_WRITE_TOKEN = "test-write-token-" + ("x" * 32)


class ApiWriteSecurityTests(unittest.TestCase):
    protected_requests = (
        (
            "POST",
            f"/api/exceptions/?order_id={_ORDER_ID}&exception_type=DELAY&description=Delay",
            None,
        ),
        ("PATCH", f"/api/exceptions/{_EXCEPTION_ID}/status?status=RESOLVED", None),
        (
            "POST",
            "/api/learning-resources/",
            {
                "title": "Resource",
                "description": "Description",
                "category": "SAFETY",
                "learning_content": "Learning content",
            },
        ),
        ("PATCH", f"/api/learning-resources/{_RESOURCE_ID}", {}),
        ("DELETE", f"/api/learning-resources/{_RESOURCE_ID}", None),
        (
            "POST",
            f"/api/partner-learning-profiles/?partner_id={_PARTNER_ID}",
            {},
        ),
        ("PATCH", f"/api/partner-learning-profiles/{_PARTNER_ID}", {}),
        (
            "POST",
            "/api/learning-progress/",
            {"partner_id": _PARTNER_ID, "resource_id": _RESOURCE_ID},
        ),
        (
            "PATCH",
            f"/api/learning-progress/{_PROGRESS_ID}",
            {"status": "IN_PROGRESS"},
        ),
        (
            "POST",
            f"/api/safety-scenarios/{_SCENARIO_ID}/attempts",
            {"partner_id": _PARTNER_ID, "response": "Pause and assess."},
        ),
        (
            "POST",
            f"/api/customer-interactions/{_SCENARIO_ID}/attempts",
            {"partner_id": _PARTNER_ID, "response": "Respond respectfully."},
        ),
    )

    def setUp(self):
        self.db = Mock()
        self.client = TestClient(app)
        self.original_overrides = app.dependency_overrides.copy()
        app.dependency_overrides[get_db] = lambda: self.db
        app.dependency_overrides.pop(require_write_access, None)

    def tearDown(self):
        app.dependency_overrides.clear()
        app.dependency_overrides.update(self.original_overrides)

    def request(self, method, path, body=None, headers=None):
        return self.client.request(
            method,
            path,
            json=body,
            headers=headers,
        )

    def test_all_database_write_routes_fail_closed_without_token(self):
        with patch("app.api.write_access.settings.WRITE_API_TOKEN", None):
            for method, path, body in self.protected_requests:
                with self.subTest(method=method, path=path):
                    response = self.request(method, path, body)
                    self.assertEqual(response.status_code, 503)
                    self.assertIn("WRITE_API_TOKEN", response.json()["detail"])

        self.db.add.assert_not_called()
        self.db.commit.assert_not_called()

    def test_all_database_write_routes_reject_missing_or_invalid_tokens(self):
        with patch(
            "app.api.write_access.settings.WRITE_API_TOKEN",
            SecretStr(_WRITE_TOKEN),
        ):
            for method, path, body in self.protected_requests:
                with self.subTest(method=method, path=path):
                    response = self.request(
                        method,
                        path,
                        body,
                        headers={"Authorization": "Bearer invalid-token"},
                    )
                    self.assertEqual(response.status_code, 401)

        self.db.add.assert_not_called()
        self.db.commit.assert_not_called()

    def test_valid_token_reaches_the_protected_handler(self):
        self.db.get.return_value = None
        with patch(
            "app.api.write_access.settings.WRITE_API_TOKEN",
            SecretStr(_WRITE_TOKEN),
        ):
            response = self.request(
                "POST",
                f"/api/exceptions/?order_id={_ORDER_ID}&exception_type=DELAY&description=Delay",
                headers={"Authorization": f"Bearer {_WRITE_TOKEN}"},
            )

        self.assertEqual(response.status_code, 404)
        self.db.get.assert_called_once()
        self.db.add.assert_not_called()

    def test_read_only_routes_remain_anonymous_and_ai_posts_have_no_write_auth(self):
        self.db.scalars.return_value.all.return_value = []
        response = self.client.get("/api/learning-resources/")
        self.assertEqual(response.status_code, 200)

        schema = self.client.get("/openapi.json").json()
        paths = schema["paths"]
        self.assertNotIn("security", paths["/api/learning-resources/"]["get"])
        self.assertNotIn("security", paths["/api/rag/ask"]["post"])
        self.assertNotIn("security", paths["/api/frontline/ask"]["post"])
        self.assertTrue(
            paths["/api/exceptions/"]["post"].get("security"),
        )


if __name__ == "__main__":
    unittest.main()
