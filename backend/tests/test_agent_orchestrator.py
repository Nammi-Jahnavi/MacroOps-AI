import unittest
from uuid import uuid4

from app.agents.contracts import (
    ToolId,
    ToolResult,
)
from app.agents.orchestrator import build_request, orchestrate
from app.agents.tool_registry import _TOOL_SPECS


ORDER_ID = "30000000-0000-0000-0000-000000000001"


class FakeRegistry:
    def __init__(self, outcomes=None):
        self.outcomes = outcomes or {}
        self.calls = []

    def execute(self, tool_id, arguments, db):
        self.calls.append((tool_id, dict(arguments), db))
        outcome = self.outcomes.get(tool_id)
        if isinstance(outcome, Exception):
            raise outcome
        if callable(outcome):
            return outcome(dict(arguments), db)
        if outcome is not None:
            return outcome
        if tool_id == ToolId.RAG_DELIVERY_RECORDS:
            order_number = arguments.get("order_number", "SYN-ORD-1")
            return ToolResult(
                tool_id=tool_id,
                status="ok",
                data=[
                    {
                        "order_id": ORDER_ID,
                        "order_number": order_number,
                        "order_status": "PLACED",
                        "delivery_status": "IN_TRANSIT",
                        "promised_delivery_at": "2026-12-12T13:00:00+00:00",
                        "delivered_at": None,
                        "sla_status": "AT_RISK",
                        "minutes_remaining": 30,
                        "minutes_overdue": 0,
                        "partner_code": "PARTNER-1",
                        "partner_name": "North Road",
                    }
                ],
            )
        if tool_id == ToolId.EXCEPTIONS_FOR_SCOPE:
            return ToolResult(tool_id=tool_id, status="ok", data=[])
        if tool_id == ToolId.SLA_RISK_PREDICTIONS:
            return ToolResult(
                tool_id=tool_id,
                status="ok",
                data={
                    "model_identifier": "synthetic_sla_risk_v1",
                    "prediction_point": "pack_completion",
                    "threshold": 0.5,
                    "experimental_notice": (
                        "Experimental SLA risk model trained on synthetic data only."
                    ),
                    "predictions": [],
                },
            )
        return ToolResult(tool_id=tool_id, status="ok", data={})


class AgentOrchestratorTests(unittest.TestCase):
    def make_request(self, question, language="en", **values):
        return build_request(question, language, **values)

    def test_intent_to_tool_mappings(self):
        cases = (
            (
                "Give me an operational overview",
                "en",
                (
                    ToolId.OPERATIONS_OVERVIEW,
                    ToolId.DELIVERY_OVERVIEW,
                ),
            ),
            (
                "Give me an overview of current delivery performance.",
                "en",
                (
                    ToolId.OPERATIONS_OVERVIEW,
                    ToolId.DELIVERY_OVERVIEW,
                ),
            ),
            (
                "परिचालन स्थिति का अवलोकन दें",
                "hi",
                (
                    ToolId.OPERATIONS_OVERVIEW,
                    ToolId.DELIVERY_OVERVIEW,
                ),
            ),
            (
                "కార్యాచరణ పరిస్థితి అవలోకనం ఇవ్వండి",
                "te",
                (
                    ToolId.OPERATIONS_OVERVIEW,
                    ToolId.DELIVERY_OVERVIEW,
                ),
            ),
            ("Show SLA breaches", "en", (ToolId.SLA_ORDERS,)),
            ("SLA उल्लंघन दिखाइए", "hi", (ToolId.SLA_ORDERS,)),
            ("SLA ఉల్లంఘనలు చూపండి", "te", (ToolId.SLA_ORDERS,)),
            (
                "Predict SLA breach risk",
                "en",
                (ToolId.SLA_RISK_PREDICTIONS,),
            ),
            (
                "What is the breach risk?",
                "en",
                (ToolId.SLA_RISK_PREDICTIONS,),
            ),
            (
                "SLA जोखिम का पूर्वानुमान",
                "hi",
                (ToolId.SLA_RISK_PREDICTIONS,),
            ),
            (
                "SLA ప్రమాద అంచనా",
                "te",
                (ToolId.SLA_RISK_PREDICTIONS,),
            ),
            (
                "What is the delivery status for SYN-ORD-1?",
                "en",
                (ToolId.RAG_DELIVERY_RECORDS,),
            ),
            (
                "ऑर्डर SYN-ORD-1 की डिलीवरी स्थिति क्या है?",
                "hi",
                (ToolId.RAG_DELIVERY_RECORDS,),
            ),
            (
                "ఆర్డర్ SYN-ORD-1 డెలివరీ స్థితి ఏమిటి?",
                "te",
                (ToolId.RAG_DELIVERY_RECORDS,),
            ),
            (
                "Show exceptions for SYN-ORD-1",
                "en",
                (
                    ToolId.RAG_DELIVERY_RECORDS,
                    ToolId.EXCEPTIONS_FOR_SCOPE,
                ),
            ),
            (
                "SYN-ORD-1 के अपवाद दिखाइए",
                "hi",
                (
                    ToolId.RAG_DELIVERY_RECORDS,
                    ToolId.EXCEPTIONS_FOR_SCOPE,
                ),
            ),
            (
                "SYN-ORD-1 సమస్యలు చూపండి",
                "te",
                (
                    ToolId.RAG_DELIVERY_RECORDS,
                    ToolId.EXCEPTIONS_FOR_SCOPE,
                ),
            ),
            (
                "Show the delivery management overview",
                "en",
                (ToolId.DELIVERY_OVERVIEW,),
            ),
            (
                "डिलीवरी प्रबंधन का अवलोकन दें",
                "hi",
                (ToolId.DELIVERY_OVERVIEW,),
            ),
            (
                "డెలివరీ నిర్వహణ అవలోకనం ఇవ్వండి",
                "te",
                (ToolId.DELIVERY_OVERVIEW,),
            ),
            ("Show partner availability", "en", (ToolId.DELIVERY_OVERVIEW,)),
            ("पार्टनर उपलब्धता बताइए", "hi", (ToolId.DELIVERY_OVERVIEW,)),
            ("పార్టనర్ లభ్యత చూపండి", "te", (ToolId.DELIVERY_OVERVIEW,)),
            (
                "Compare partner performance",
                "en",
                (ToolId.RAG_PARTNER_RECORDS,),
            ),
            (
                "Which delivery partners need attention and why?",
                "en",
                (ToolId.RAG_PARTNER_RECORDS,),
            ),
            (
                "Summarize delivery partner performance.",
                "en",
                (ToolId.RAG_PARTNER_RECORDS,),
            ),
            (
                "पार्टनर प्रदर्शन की तुलना करें",
                "hi",
                (ToolId.RAG_PARTNER_RECORDS,),
            ),
            (
                "పార్టనర్ పనితీరును పోల్చండి",
                "te",
                (ToolId.RAG_PARTNER_RECORDS,),
            ),
        )

        for question, language, expected_tools in cases:
            with self.subTest(question=question, language=language):
                registry = FakeRegistry()
                result = orchestrate(
                    self.make_request(question, language),
                    db=object(),
                    registry=registry,
                )
                self.assertEqual(
                    tuple(call[0] for call in registry.calls),
                    expected_tools,
                )
                self.assertIn(result.status, {"ok", "partial", "unavailable"})

    def test_greetings_and_small_talk_require_no_tools_in_all_languages(self):
        cases = (
            ("Hello", "en"),
            ("नमस्ते", "hi"),
            ("నమస్కారం", "te"),
            ("Thank you", "en"),
        )
        for question, language in cases:
            with self.subTest(question=question, language=language):
                registry = FakeRegistry()
                result = orchestrate(
                    self.make_request(question, language),
                    db=object(),
                    registry=registry,
                )
                self.assertEqual(result.status, "ok")
                self.assertEqual(registry.calls, [])

    def test_ambiguous_and_unsupported_questions_execute_no_tools(self):
        cases = (
            ("What is happening?", "en", "unsupported"),
            ("Show exceptions", "en", "needs_clarification"),
            ("What is the status of order?", "en", "needs_clarification"),
            ("Show SLA status for order", "en", "needs_clarification"),
            (
                "Show SLA status",
                "en",
                "needs_clarification",
                {"order_id": uuid4()},
            ),
            ("Assign a rider to SYN-ORD-1", "en", "unsupported"),
        )
        for case in cases:
            question, language, expected_status = case[:3]
            request_options = case[3] if len(case) == 4 else {}
            with self.subTest(question=question):
                registry = FakeRegistry()
                result = orchestrate(
                    self.make_request(question, language, **request_options),
                    db=object(),
                    registry=registry,
                )
                self.assertEqual(result.status, expected_status)
                self.assertEqual(registry.calls, [])

    def test_write_actions_are_rejected_before_order_retrieval_in_all_languages(self):
        cases = (
            (
                "Assign a delivery partner to order SYN-ORD-101.",
                "en",
                "cannot dispatch, assign, create, or update",
            ),
            (
                "Update an exception for order SYN-ORD-101.",
                "en",
                "cannot dispatch, assign, create, or update",
            ),
            (
                "ऑर्डर SYN-ORD-101 के लिए डिलीवरी पार्टनर नियुक्त करें।",
                "hi",
                "डिस्पैच, असाइन, निर्माण या रिकॉर्ड अपडेट नहीं कर सकता",
            ),
            (
                "ऑर्डर SYN-ORD-101 के लिए अपवाद को अपडेट करें।",
                "hi",
                "डिस्पैच, असाइन, निर्माण या रिकॉर्ड अपडेट नहीं कर सकता",
            ),
            (
                "SYN-ORD-101 के लिए राइडर असाइन करें।",
                "hi",
                "डिस्पैच, असाइन, निर्माण या रिकॉर्ड अपडेट नहीं कर सकता",
            ),
            (
                "SYN-ORD-101 కోసం డెలివరీ భాగస్వామిని కేటాయించండి.",
                "te",
                "రికార్డు మార్పులు చేయదు",
            ),
            (
                "SYN-ORD-101 కోసం ఎక్సెప్షన్‌ను నవీకరించండి.",
                "te",
                "రికార్డు మార్పులు చేయదు",
            ),
            (
                "SYN-ORD-101 కోసం రైడర్‌ను కేటాయించండి.",
                "te",
                "రికార్డు మార్పులు చేయదు",
            ),
        )
        for question, language, refusal_text in cases:
            with self.subTest(question=question, language=language):
                registry = FakeRegistry()
                result = orchestrate(
                    self.make_request(question, language),
                    db=object(),
                    registry=registry,
                )
                self.assertEqual(result.status, "unsupported")
                self.assertEqual(result.evidence, [])
                self.assertEqual(registry.calls, [])
                self.assertIn(refusal_text, result.answer)

    def test_explicit_order_number_is_trimmed_and_preserved_in_tool_call(self):
        registry = FakeRegistry()
        request = self.make_request(
            "Show delivery status for SYN-ORD-42",
            order_number="  SYN-ORD-42  ",
        )

        result = orchestrate(request, db=object(), registry=registry)

        self.assertIn(result.status, {"ok", "not_found"})
        self.assertEqual(
            registry.calls[0][1],
            {"order_number": "SYN-ORD-42"},
        )

    def test_conflicting_or_multiple_order_references_are_rejected(self):
        cases = (
            self.make_request(
                "Show status for SYN-ORD-1",
                order_number="SYN-ORD-2",
            ),
            self.make_request(
                "Compare SYN-ORD-1 with SYN-ORD-2 delivery status",
            ),
        )
        for request in cases:
            with self.subTest(question=request.question):
                registry = FakeRegistry()
                result = orchestrate(request, db=object(), registry=registry)
                self.assertEqual(result.status, "needs_clarification")
                self.assertEqual(registry.calls, [])

    def test_uuid_and_exception_id_are_not_treated_as_order_numbers(self):
        uuid_question = self.make_request(
            f"Show delivery status for {ORDER_ID}"
        )
        exception_request = self.make_request(
            "Show exceptions for SYN-ORD-1",
            exception_id=uuid4(),
        )

        for request in (uuid_question, exception_request):
            with self.subTest(question=request.question):
                registry = FakeRegistry()
                result = orchestrate(request, db=object(), registry=registry)
                self.assertEqual(result.status, "needs_clarification")
                self.assertEqual(registry.calls, [])

    def test_unknown_order_stops_before_exception_retrieval(self):
        registry = FakeRegistry({
            ToolId.RAG_DELIVERY_RECORDS: ToolResult(
                tool_id=ToolId.RAG_DELIVERY_RECORDS,
                status="not_found",
                data=[],
            )
        })

        result = orchestrate(
            self.make_request("Show exceptions for SYN-ORD-404"),
            db=object(),
            registry=registry,
        )

        self.assertEqual(result.status, "not_found")
        self.assertEqual(result.evidence, [])
        self.assertEqual(len(registry.calls), 1)
        self.assertEqual(registry.calls[0][0], ToolId.RAG_DELIVERY_RECORDS)

    def test_unavailable_order_preflight_stops_before_exception_retrieval(self):
        registry = FakeRegistry({
            ToolId.RAG_DELIVERY_RECORDS: ToolResult(
                tool_id=ToolId.RAG_DELIVERY_RECORDS,
                status="unavailable",
                error_code="tool_execution_failed",
            )
        })

        result = orchestrate(
            self.make_request("Show exceptions for SYN-ORD-404"),
            db=object(),
            registry=registry,
        )

        self.assertEqual(result.status, "unavailable")
        self.assertEqual(len(registry.calls), 1)
        self.assertEqual(registry.calls[0][0], ToolId.RAG_DELIVERY_RECORDS)

    def test_exception_preflight_is_sequential_and_preserves_exact_scope(self):
        db = object()
        registry = FakeRegistry()

        result = orchestrate(
            self.make_request(
                "Show exceptions for SYN-ORD-42",
                order_number=" SYN-ORD-42 ",
            ),
            db=db,
            registry=registry,
        )

        self.assertEqual(result.status, "ok")
        self.assertEqual(
            [call[0] for call in registry.calls],
            [
                ToolId.RAG_DELIVERY_RECORDS,
                ToolId.EXCEPTIONS_FOR_SCOPE,
            ],
        )
        self.assertEqual(
            [call[1] for call in registry.calls],
            [
                {"order_number": "SYN-ORD-42"},
                {"order_number": "SYN-ORD-42"},
            ],
        )
        self.assertTrue(all(call[2] is db for call in registry.calls))

    def test_exception_retrieval_failure_keeps_verified_order_evidence(self):
        registry = FakeRegistry({
            ToolId.EXCEPTIONS_FOR_SCOPE: ToolResult(
                tool_id=ToolId.EXCEPTIONS_FOR_SCOPE,
                status="unavailable",
                error_code="tool_execution_failed",
            )
        })

        result = orchestrate(
            self.make_request("Show exceptions for SYN-ORD-42"),
            db=object(),
            registry=registry,
        )

        self.assertEqual(result.status, "partial")
        self.assertTrue(
            any(fact.field == "order_number" for fact in result.evidence)
        )
        self.assertEqual(len(registry.calls), 2)

    def test_partial_and_unavailable_tool_results_are_explicit_and_sanitized(self):
        partial_registry = FakeRegistry({
            ToolId.RAG_PARTNER_RECORDS: ToolResult(
                tool_id=ToolId.RAG_PARTNER_RECORDS,
                status="partial",
                data={
                    "partners": [
                        {
                            "partner_code": "PARTNER-7",
                            "partner_name": "North Road",
                            "availability_status": "AVAILABLE",
                            "total_deliveries": 2,
                            "active_deliveries": 1,
                            "completed_deliveries": 1,
                        }
                    ],
                    "performance": None,
                },
                warnings=["performance data is unavailable."],
            )
        })
        partial = orchestrate(
            self.make_request("Compare partner performance"),
            db=object(),
            registry=partial_registry,
        )
        self.assertEqual(partial.status, "partial")
        self.assertTrue(any(f.value == "PARTNER-7" for f in partial.evidence))
        self.assertTrue(any("performance" in warning for warning in partial.warnings))

        failing_registry = FakeRegistry({
            ToolId.SLA_ORDERS: RuntimeError("sensitive internal exception text")
        })
        unavailable = orchestrate(
            self.make_request("Show SLA breaches"),
            db=object(),
            registry=failing_registry,
        )
        self.assertEqual(unavailable.status, "unavailable")
        self.assertNotIn("sensitive", unavailable.answer)
        self.assertNotIn("sensitive", " ".join(unavailable.warnings))

    def test_general_overview_executes_sequentially_with_one_session(self):
        db = object()
        registry = FakeRegistry()

        result = orchestrate(
            self.make_request("Give me an operational overview"),
            db=db,
            registry=registry,
        )

        self.assertEqual(result.status, "ok")
        self.assertEqual(
            [call[0] for call in registry.calls],
            [ToolId.OPERATIONS_OVERVIEW, ToolId.DELIVERY_OVERVIEW],
        )
        self.assertTrue(all(call[2] is db for call in registry.calls))

    def test_partial_multi_tool_execution_keeps_successful_evidence(self):
        registry = FakeRegistry({
            ToolId.DELIVERY_OVERVIEW: ToolResult(
                tool_id=ToolId.DELIVERY_OVERVIEW,
                status="unavailable",
                error_code="tool_execution_failed",
            )
        })

        result = orchestrate(
            self.make_request("Give me an operational overview"),
            db=object(),
            registry=registry,
        )

        self.assertEqual(result.status, "partial")
        self.assertEqual(len(registry.calls), 2)

    def test_predictions_without_model_version_are_unavailable(self):
        registry = FakeRegistry()

        result = orchestrate(
            self.make_request("Predict SLA breach risk"),
            db=object(),
            registry=registry,
        )

        self.assertEqual(
            [call[0] for call in registry.calls],
            [ToolId.SLA_RISK_PREDICTIONS],
        )
        self.assertEqual(result.status, "unavailable")
        self.assertEqual(result.evidence, [])
        self.assertTrue(
            any("model version" in warning for warning in result.warnings)
        )
        self.assertNotIn("predicted_breach", result.answer)

    def test_scoped_prediction_is_rejected_without_tool_execution(self):
        registry = FakeRegistry()

        result = orchestrate(
            self.make_request(
                "Predict SLA risk for SYN-ORD-1",
            ),
            db=object(),
            registry=registry,
        )

        self.assertEqual(result.status, "unsupported")
        self.assertEqual(registry.calls, [])

    def test_no_write_capable_tool_is_registered_or_selected(self):
        self.assertEqual(
            {tool_id.value for tool_id in _TOOL_SPECS},
            {tool_id.value for tool_id in ToolId},
        )
        self.assertTrue(all(spec.read_only is True for spec in _TOOL_SPECS.values()))

        registry = FakeRegistry()
        orchestrate(
            self.make_request("Give me an operational overview"),
            db=object(),
            registry=registry,
        )
        self.assertTrue(all(call[0] in ToolId for call in registry.calls))

    def test_result_statuses_for_clarification_and_unsupported_are_distinct(self):
        clarify_registry = FakeRegistry()
        clarify = orchestrate(
            self.make_request("Show exceptions"),
            db=object(),
            registry=clarify_registry,
        )
        unsupported_registry = FakeRegistry()
        unsupported = orchestrate(
            self.make_request("Tell me a joke"),
            db=object(),
            registry=unsupported_registry,
        )

        self.assertEqual(clarify.status, "needs_clarification")
        self.assertEqual(unsupported.status, "unsupported")
        self.assertEqual(clarify_registry.calls, [])
        self.assertEqual(unsupported_registry.calls, [])

    def test_build_request_creates_uuid_and_preserves_language(self):
        request = build_request("Show SLA breaches", "te")
        self.assertIsNotNone(request.request_id)
        self.assertEqual(request.language, "te")


if __name__ == "__main__":
    unittest.main()
