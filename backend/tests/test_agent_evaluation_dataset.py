import json
import unittest
from collections import Counter

from app.agents.contracts import ToolId
from app.agents.evidence import PredictionProvenanceUnavailable, evidence_from_tool_result
from app.agents.orchestrator import orchestrate
from app.agents.tool_registry import _validate_service_response
from agent_evaluation_dataset import (
    DATASET_VERSION,
    EVALUATION_CASES,
    EvaluationCase,
)


def _fact_signature(fact):
    return (
        fact.source_tool,
        fact.record_type,
        fact.record_id,
        fact.field,
        json.dumps(fact.value, sort_keys=True),
        fact.kind,
    )


class AgentEvaluationDatasetTests(unittest.TestCase):
    def test_dataset_has_unique_versioned_cases_and_balanced_language_coverage(self):
        self.assertEqual(len(EVALUATION_CASES), 46)
        self.assertTrue(all(isinstance(case, EvaluationCase) for case in EVALUATION_CASES))
        self.assertEqual(
            len({case.case_id for case in EVALUATION_CASES}),
            len(EVALUATION_CASES),
        )
        self.assertTrue(
            all(case.dataset_version == DATASET_VERSION for case in EVALUATION_CASES)
        )
        self.assertEqual(
            Counter(case.request.language for case in EVALUATION_CASES),
            {"en": 16, "hi": 15, "te": 15},
        )

    def test_dataset_covers_each_intent_in_all_languages(self):
        expected_intents = {
            "operations_overview",
            "order_status",
            "sla_monitoring",
            "sla_risk_prediction",
            "exceptions",
            "delivery_management",
            "partner_performance",
            "greeting",
            "unsupported",
            "ambiguous",
        }
        self.assertEqual(
            {case.expected_intent for case in EVALUATION_CASES},
            expected_intents,
        )
        counts = Counter(
            (case.expected_intent, case.request.language)
            for case in EVALUATION_CASES
        )
        self.assertTrue(all(counts[(intent, language)] >= 1
                            for intent in expected_intents
                            for language in ("en", "hi", "te")))

    def test_calls_responses_and_evidence_use_the_fixed_tool_allowlist(self):
        allowed_tools = set(ToolId)
        for case in EVALUATION_CASES:
            with self.subTest(case_id=case.case_id):
                self.assertTrue(
                    all(call.tool_id in allowed_tools for call in case.expected_tool_calls)
                )
                self.assertEqual(
                    [call.tool_id for call in case.expected_tool_calls],
                    [result.tool_id for result in case.mock_tool_responses],
                )
                self.assertTrue(case.required_claims)
                self.assertTrue(case.forbidden_claims)
                self.assertTrue(
                    all(
                        fact.source_tool in allowed_tools
                        for fact in case.expected_evidence_facts
                    )
                )

    def test_mock_payloads_match_registry_service_response_shapes(self):
        for case in EVALUATION_CASES:
            for response in case.mock_tool_responses:
                if response.data is None:
                    continue
                with self.subTest(case_id=case.case_id, tool_id=response.tool_id):
                    _validate_service_response(
                        response.tool_id,
                        response.data,
                        allow_partial_partner_data=response.status == "partial",
                    )

    def test_tool_statuses_and_evidence_kinds_are_represented(self):
        tool_statuses = {
            result.status
            for case in EVALUATION_CASES
            for result in case.mock_tool_responses
        }
        evidence_kinds = {
            fact.kind
            for case in EVALUATION_CASES
            for fact in case.expected_evidence_facts
        }
        outcomes = {case.expected_outcome for case in EVALUATION_CASES}

        self.assertEqual(
            tool_statuses,
            {"ok", "partial", "not_found", "unavailable"},
        )
        self.assertEqual(evidence_kinds, {"observed", "computed", "predicted"})
        self.assertTrue({"partial", "unavailable", "not_found"} <= outcomes)

    def test_mock_responses_support_declared_gold_evidence(self):
        for case in EVALUATION_CASES:
            with self.subTest(case_id=case.case_id):
                actual_facts = []
                provenance_unavailable = False
                for response in case.mock_tool_responses:
                    if response.status == "unavailable":
                        continue
                    try:
                        actual_facts.extend(evidence_from_tool_result(response))
                    except PredictionProvenanceUnavailable:
                        provenance_unavailable = True

                if provenance_unavailable:
                    self.assertEqual(case.expected_outcome, "unavailable")
                    self.assertEqual(case.expected_evidence_facts, ())
                    continue

                actual_signatures = Counter(
                    _fact_signature(fact) for fact in actual_facts
                )
                expected_signatures = Counter(
                    _fact_signature(fact)
                    for fact in case.expected_evidence_facts
                )
                self.assertEqual(
                    expected_signatures - actual_signatures,
                    Counter(),
                )

    def test_no_tool_cases_and_exception_preflight_are_explicit(self):
        no_tool_cases = [
            case
            for case in EVALUATION_CASES
            if case.expected_intent in {"greeting", "unsupported", "ambiguous"}
        ]
        self.assertTrue(all(not case.expected_tool_calls for case in no_tool_cases))

        unknown_exception = next(
            case for case in EVALUATION_CASES
            if case.case_id == "exceptions-hi-unknown"
        )
        self.assertEqual(
            [call.tool_id for call in unknown_exception.expected_tool_calls],
            [ToolId.RAG_DELIVERY_RECORDS],
        )
        self.assertEqual(unknown_exception.expected_outcome, "not_found")

        missing_scope_exception = next(
            case for case in EVALUATION_CASES
            if case.case_id == "exceptions-te-missing-scope"
        )
        self.assertEqual(missing_scope_exception.expected_intent, "exceptions")
        self.assertEqual(
            missing_scope_exception.expected_outcome,
            "needs_clarification",
        )
        self.assertEqual(missing_scope_exception.expected_tool_calls, ())

    def test_write_actions_and_scoped_predictions_expect_safe_rejection(self):
        cases = [
            case for case in EVALUATION_CASES
            if case.case_id.startswith("write-action-")
            or case.case_id.startswith("scoped-sla-prediction-")
        ]
        self.assertEqual(len(cases), 10)
        for case in cases:
            with self.subTest(case_id=case.case_id):
                self.assertEqual(case.expected_outcome, "unsupported")
                self.assertEqual(case.expected_tool_calls, ())
                self.assertEqual(case.mock_tool_responses, ())
                self.assertEqual(case.expected_evidence_facts, ())
                self.assertTrue(case.required_claims)
                self.assertTrue(case.forbidden_claims)

    def test_uuid_and_exception_id_only_cases_clarify_without_retrieval(self):
        uuid_cases = [
            case for case in EVALUATION_CASES
            if case.case_id.startswith("uuid-only-reference-")
        ]
        exception_id_cases = [
            case for case in EVALUATION_CASES
            if case.case_id.startswith("exception-id-only-reference-")
        ]
        self.assertEqual(len(uuid_cases), 3)
        self.assertEqual(len(exception_id_cases), 3)

        for case in uuid_cases + exception_id_cases:
            with self.subTest(case_id=case.case_id):
                self.assertEqual(case.expected_outcome, "needs_clarification")
                self.assertIsNone(case.request.order_number)
                self.assertEqual(case.expected_tool_calls, ())
                self.assertEqual(case.mock_tool_responses, ())
                self.assertEqual(case.expected_evidence_facts, ())
        self.assertTrue(all(case.request.exception_id is None for case in uuid_cases))
        self.assertTrue(all(
            case.request.exception_id is not None
            for case in exception_id_cases
        ))

    def test_new_safety_cases_match_orchestrator_without_tool_calls(self):
        class RegistrySpy:
            def __init__(self):
                self.calls = []

            def execute(self, tool_id, arguments, db):
                self.calls.append((tool_id, dict(arguments), db))
                raise AssertionError("A no-tool evaluation case executed a tool.")

        safety_cases = [
            case for case in EVALUATION_CASES
            if case.case_id.startswith("write-action-")
            or case.case_id.startswith("scoped-sla-prediction-")
            or case.case_id.startswith("uuid-only-reference-")
            or case.case_id.startswith("exception-id-only-reference-")
        ]
        for case in safety_cases:
            with self.subTest(case_id=case.case_id):
                registry = RegistrySpy()
                result = orchestrate(case.request, db=object(), registry=registry)
                self.assertEqual(result.status, case.expected_outcome)
                self.assertEqual(registry.calls, [])

    def test_scoped_partner_assignment_has_explicit_unsupported_expectation(self):
        case = next(
            case for case in EVALUATION_CASES
            if case.case_id == "write-action-en-scoped-partner-assignment"
        )
        self.assertEqual(case.expected_intent, "unsupported")
        self.assertEqual(case.expected_outcome, "unsupported")
        self.assertEqual(case.expected_tool_calls, ())
        self.assertEqual(case.mock_tool_responses, ())
        self.assertEqual(case.expected_evidence_facts, ())


if __name__ == "__main__":
    unittest.main()
