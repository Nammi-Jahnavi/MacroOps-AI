import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from app.services.gemini_service import (
    GeminiServiceError,
    generate_response,
)


class GeminiServiceTests(unittest.TestCase):
    def test_successful_response_is_trimmed_and_uses_bounded_timeout(self):
        client = Mock()
        client.models.generate_content.return_value = SimpleNamespace(
            text="  Grounded answer.  ",
        )

        with patch("app.services.gemini_service.client", client):
            answer = generate_response("Summarize the supplied evidence.")

        self.assertEqual(answer, "Grounded answer.")
        config = client.models.generate_content.call_args.kwargs["config"]
        self.assertEqual(config.http_options.timeout, 20_000)

    def test_empty_provider_response_is_an_explicit_failure(self):
        client = Mock()
        client.models.generate_content.return_value = SimpleNamespace(text=" ")

        with patch("app.services.gemini_service.client", client):
            with self.assertRaisesRegex(
                GeminiServiceError,
                "empty response",
            ):
                generate_response("Question with evidence.")

    def test_provider_errors_do_not_expose_raw_details(self):
        client = Mock()
        client.models.generate_content.side_effect = RuntimeError(
            "sensitive-test-token must not be surfaced",
        )

        with patch("app.services.gemini_service.client", client):
            with self.assertLogs(
                "app.services.gemini_service",
                level="WARNING",
            ) as captured_logs:
                with self.assertRaises(GeminiServiceError) as error:
                    generate_response("Question with evidence.")

        self.assertNotIn("sensitive-test-token", str(error.exception))
        self.assertNotIn("sensitive-test-token", "\n".join(captured_logs.output))

    def test_blank_prompt_does_not_call_provider(self):
        client = Mock()

        with patch("app.services.gemini_service.client", client):
            answer = generate_response("  ")

        self.assertIn("provide a question", answer)
        client.models.generate_content.assert_not_called()


if __name__ == "__main__":
    unittest.main()
