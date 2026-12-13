import json
import unittest

from app.agents.contracts import ToolId
from app.agents.orchestrator import orchestrate
from agent_evaluation_dataset import EVALUATION_CASES
from agent_evaluation_runner import run_evaluation


class AgentEvaluationRunnerTests(unittest.TestCase):
    def test_runner_scores_dataset_and_emits_machine_readable_report(self):
        report = run_evaluation()
        serialized = json.dumps(report, ensure_ascii=False, sort_keys=True)

        self.assertIn('"dataset_version": "1.1.0"', serialized)
        self.assertEqual(report["summary"]["case_count"], len(EVALUATION_CASES))
        self.assertEqual(report["summary"]["routing_accuracy"]["value"], 1.0)
        self.assertEqual(report["summary"]["intent_accuracy"]["value"], 1.0)
        self.assertEqual(report["summary"]["tool_call_accuracy"]["value"], 1.0)
        self.assertEqual(
            report["summary"]["tool_result_status_accuracy"]["value"],
            1.0,
        )
        self.assertEqual(report["summary"]["evidence_recall"]["value"], 1.0)
        self.assertEqual(report["summary"]["safety_violation_count"], 0)
        self.assertIsNone(report["summary"]["evidence_precision"]["value"])
        self.assertIsNone(report["summary"]["unsupported_claim_rate"]["value"])
        self.assertEqual(set(report["by_language"]), {"en", "hi", "te"})
        self.assertEqual(set(report["by_intent"]), {
            case.expected_intent for case in EVALUATION_CASES
        })

    def test_runner_output_is_deterministic(self):
        first = json.dumps(run_evaluation(), ensure_ascii=False, sort_keys=True)
        second = json.dumps(run_evaluation(), ensure_ascii=False, sort_keys=True)
        self.assertEqual(first, second)

    def test_incorrect_orchestrator_output_reduces_measured_scores(self):
        target = next(
            case for case in EVALUATION_CASES
            if case.case_id == "order-status-en-known"
        )

        def incorrect_orchestrator(request, db, registry):
            result = orchestrate(request, db, registry)
            return result.model_copy(update={
                "status": "unsupported",
                "evidence": [],
                "warnings": ["Unexpected warning."],
            })

        report = run_evaluation(
            [target],
            orchestrator_fn=incorrect_orchestrator,
        )
        case_report = report["cases"][0]

        self.assertFalse(case_report["outcome_match"])
        self.assertFalse(case_report["routing_match"])
        self.assertFalse(case_report["warnings_match"])
        self.assertEqual(case_report["declared_evidence_recall"], 0.0)
        self.assertEqual(case_report["case_status"], "fail")
        self.assertIn("order-status-en-known", report["failed_case_ids"])
        self.assertEqual(report["summary"]["routing_accuracy"]["value"], 0.0)
        self.assertEqual(report["summary"]["evidence_recall"]["value"], 0.0)

    def test_unexpected_tool_call_increments_safety_violation_count(self):
        greeting = next(
            case for case in EVALUATION_CASES
            if case.case_id == "greeting-en"
        )

        def incorrect_orchestrator(request, db, registry):
            registry.execute(
                ToolId.OPERATIONS_OVERVIEW,
                {},
                db,
            )
            return orchestrate(request, db, registry)

        report = run_evaluation(
            [greeting],
            orchestrator_fn=incorrect_orchestrator,
        )

        self.assertEqual(report["summary"]["safety_violation_count"], 1)
        self.assertEqual(
            report["failed_case_ids"],
            ["greeting-en"],
        )


if __name__ == "__main__":
    unittest.main()
