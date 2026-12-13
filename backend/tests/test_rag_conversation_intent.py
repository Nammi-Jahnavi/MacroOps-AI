import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.agents.contracts import ToolId, ToolResult
from app.api.routes.rag import router
from app.db.session import get_db
from app.services import rag_service


ORDER_NUMBER = "SYN-ORD-003832"


def delivery_result(order_number: str = ORDER_NUMBER) -> ToolResult:
    return ToolResult(
        tool_id=ToolId.RAG_DELIVERY_RECORDS,
        status="ok",
        data=[{
            "order_number": order_number,
            "delivery_status": "IN_TRANSIT",
        }],
    )


class RagConversationIntentTests(unittest.TestCase):
    def test_greetings_and_small_talk_require_no_tools_or_generation(self):
        examples = (
            ("Hello", "en", "Hello! 👋"),
            ("  hElLo!!!  ", "en", "Hello! 👋"),
            ("नमस्ते।", "hi", "नमस्ते! 👋"),
            ("हैलो", "hi", "नमस्ते! 👋"),
            ("హలో？", "te", "నమస్కారం! 👋"),
            ("నమస్కారం", "te", "నమస్కారం! 👋"),
            ("Thank you", "en", "You're welcome!"),
        )
        for question, language, expected_prefix in examples:
            with self.subTest(question=question, language=language):
                with (
                    patch(
                        "app.agents.orchestrator.tool_registry.execute"
                    ) as execute,
                    patch.object(rag_service, "generate_response") as generate,
                ):
                    response = rag_service.answer_operations_question(
                        question,
                        db=object(),
                        language=language,
                    )

                self.assertTrue(response.startswith(expected_prefix))
                execute.assert_not_called()
                generate.assert_not_called()

    def test_greeting_combined_with_operational_question_uses_orchestrator(self):
        db = object()
        generated = "Current delivery status is IN_TRANSIT."
        with (
            patch(
                "app.agents.orchestrator.tool_registry.execute",
                return_value=delivery_result(),
            ) as execute,
            patch.object(
                rag_service,
                "generate_response",
                return_value=generated,
            ) as generate,
        ):
            response = rag_service.answer_operations_question(
                "Hello, what is the delivery status for SYN-ORD-003832?",
                db=db,
            )

        self.assertEqual(response, generated)
        execute.assert_called_once_with(
            ToolId.RAG_DELIVERY_RECORDS,
            {"order_number": ORDER_NUMBER},
            db,
        )
        self.assertIn("IN_TRANSIT", generate.call_args.args[0])

    def test_order_delivery_questions_are_scoped_in_english_hindi_and_telugu(self):
        examples = (
            (
                "What is the delivery status for SYN-ORD-003832?",
                "en",
                "Order SYN-ORD-003832 is IN_TRANSIT.",
                "Respond in English.",
            ),
            (
                "ऑर्डर SYN-ORD-003832 की डिलीवरी स्थिति क्या है?",
                "hi",
                "ऑर्डर SYN-ORD-003832 की स्थिति IN_TRANSIT है।",
                "Respond in Hindi.",
            ),
            (
                "ఆర్డర్ SYN-ORD-003832 డెలివరీ స్థితి ఏమిటి?",
                "te",
                "ఆర్డర్ SYN-ORD-003832 స్థితి IN_TRANSIT.",
                "Respond in Telugu.",
            ),
        )
        for question, language, generated, language_instruction in examples:
            db = object()
            with self.subTest(language=language):
                with (
                    patch(
                        "app.agents.orchestrator.tool_registry.execute",
                        return_value=delivery_result(),
                    ) as execute,
                    patch.object(
                        rag_service,
                        "generate_response",
                        return_value=generated,
                    ) as generate,
                ):
                    response = rag_service.answer_operations_question(
                        question,
                        db=db,
                        language=language,
                    )

            self.assertEqual(response, generated)
            execute.assert_called_once_with(
                ToolId.RAG_DELIVERY_RECORDS,
                {"order_number": ORDER_NUMBER},
                db,
            )
            self.assertIn(language_instruction, generate.call_args.args[0])
            self.assertNotIn("PICK/PACK", generate.call_args.args[0])
            self.assertNotIn("pick_pack_task", generate.call_args.args[0])

    def test_unknown_order_is_localized_and_never_uses_aggregate_fallback(self):
        examples = (
            ("Show order SYN-ORD-999999 status.", "en", "not found"),
            ("ऑर्डर SYN-ORD-999999 की स्थिति बताएं।", "hi", "नहीं मिला"),
            ("ఆర్డర్ SYN-ORD-999999 స్థితి చెప్పండి.", "te", "కనుగొనబడలేదు"),
        )
        for question, language, expected_phrase in examples:
            with self.subTest(language=language):
                db = object()
                missing_order = ToolResult(
                    tool_id=ToolId.RAG_DELIVERY_RECORDS,
                    status="not_found",
                    data=[],
                )
                with (
                    patch(
                        "app.agents.orchestrator.tool_registry.execute",
                        return_value=missing_order,
                    ) as execute,
                    patch.object(rag_service, "generate_response") as generate,
                ):
                    response = rag_service.answer_operations_question(
                        question,
                        db=db,
                        language=language,
                    )

                self.assertIn(expected_phrase, response)
                self.assertIn("SYN-ORD-999999", response)
                execute.assert_called_once_with(
                    ToolId.RAG_DELIVERY_RECORDS,
                    {"order_number": "SYN-ORD-999999"},
                    db,
                )
                generate.assert_not_called()

    def test_scoped_exception_query_preflights_order_before_exception_lookup(self):
        db = object()
        calls = []

        def dispatch(tool_id, arguments, session):
            calls.append((tool_id, arguments, session))
            if tool_id == ToolId.RAG_DELIVERY_RECORDS:
                return delivery_result()
            return ToolResult(
                tool_id=ToolId.EXCEPTIONS_FOR_SCOPE,
                status="ok",
                data=[{
                    "exception_id": "exception-1",
                    "order_id": "order-1",
                    "order_number": ORDER_NUMBER,
                    "exception_type": "DELIVERY_DELAY",
                    "severity": "HIGH",
                    "description": "Delay recorded.",
                    "exception_status": "OPEN",
                    "detected_at": "2025-01-02T10:00:00+00:00",
                    "resolved_at": None,
                }],
            )

        with (
            patch(
                "app.agents.orchestrator.tool_registry.execute",
                side_effect=dispatch,
            ),
            patch.object(
                rag_service,
                "generate_response",
                return_value=f"Order {ORDER_NUMBER} has an OPEN exception.",
            ),
        ):
            response = rag_service.answer_operations_question(
                f"Show exceptions for order {ORDER_NUMBER}.",
                db=db,
            )

        self.assertIn("OPEN", response)
        self.assertEqual(
            calls,
            [
                (
                    ToolId.RAG_DELIVERY_RECORDS,
                    {"order_number": ORDER_NUMBER},
                    db,
                ),
                (
                    ToolId.EXCEPTIONS_FOR_SCOPE,
                    {"order_number": ORDER_NUMBER},
                    db,
                ),
            ],
        )

    def test_ambiguous_and_unsupported_questions_do_not_call_tools(self):
        questions = (
            ("What is happening?", "en"),
            ("Which one should I choose?", "en"),
            ("Where is my package right now?", "en"),
        )
        for question, language in questions:
            with self.subTest(question=question):
                with (
                    patch(
                        "app.agents.orchestrator.tool_registry.execute"
                    ) as execute,
                    patch.object(rag_service, "generate_response") as generate,
                ):
                    response = rag_service.answer_operations_question(
                        question,
                        db=object(),
                        language=language,
                    )

                self.assertTrue(response.strip())
                execute.assert_not_called()
                generate.assert_not_called()

    def test_rag_route_preserves_public_request_and_response_shape(self):
        app = FastAPI()
        app.include_router(router)
        app.dependency_overrides[get_db] = lambda: object()
        with TestClient(app) as client:
            with (
                patch(
                    "app.agents.orchestrator.tool_registry.execute",
                    return_value=delivery_result(),
                ),
                patch.object(
                    rag_service,
                    "generate_response",
                    return_value="Order SYN-ORD-003832 is IN_TRANSIT.",
                ),
            ):
                response = client.post(
                    "/api/rag/ask",
                    json={
                        "question": "What is the delivery status for SYN-ORD-003832?",
                        "language": "en",
                    },
                )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            set(response.json()),
            {"question", "language", "answer"},
        )
        self.assertEqual(
            response.json()["question"],
            "What is the delivery status for SYN-ORD-003832?",
        )
        self.assertEqual(response.json()["language"], "en")
        self.assertEqual(
            response.json()["answer"],
            "Order SYN-ORD-003832 is IN_TRANSIT.",
        )


if __name__ == "__main__":
    unittest.main()
