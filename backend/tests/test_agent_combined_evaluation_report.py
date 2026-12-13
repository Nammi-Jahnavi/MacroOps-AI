import json
import unittest

from agent_combined_evaluation_report import build_combined_report


class AgentCombinedEvaluationReportTests(unittest.TestCase):
    def test_combined_report_contains_both_evaluations_and_explicit_provenance(self):
        report = build_combined_report()
        metrics = report["combined_metrics"]

        self.assertEqual(report["report_version"], "1.0.0")
        self.assertTrue(report["data_provenance"]["synthetic_data_only"])
        self.assertEqual(report["data_provenance"]["live_database_calls"], 0)
        self.assertEqual(report["data_provenance"]["gemini_calls"], 0)
        self.assertEqual(metrics["routing_case_count"], 46)
        self.assertEqual(metrics["claim_scenario_count"], 8)
        self.assertEqual(metrics["claim_count"], 17)
        self.assertEqual(metrics["routing_accuracy"]["value"], 1.0)
        self.assertEqual(metrics["tool_call_accuracy"]["value"], 1.0)
        self.assertEqual(metrics["evidence_recall"]["value"], 1.0)
        self.assertIsNone(metrics["evidence_precision"]["value"])
        self.assertEqual(metrics["claim_classification_accuracy"], 1.0)
        self.assertEqual(metrics["exact_claim_precision"], 1.0)
        self.assertEqual(metrics["exact_claim_recall"], 1.0)
        self.assertEqual(metrics["evidence_link_precision"], 1.0)
        self.assertEqual(metrics["evidence_link_recall"], 1.0)

        answer_quality = report["claim_evaluation"]["actual_ai_answer_quality"]
        self.assertIsNone(answer_quality["value"])
        self.assertEqual(answer_quality["status"], "unscored")
        self.assertTrue(report["known_limitations"])
        self.assertTrue(report["unscored_metrics"]["aggregate_null_metrics"])
        json.dumps(report, ensure_ascii=False, sort_keys=True)

    def test_combined_report_is_deterministic(self):
        first = json.dumps(
            build_combined_report(),
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        second = json.dumps(
            build_combined_report(),
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        self.assertEqual(first, second)

    def test_gold_copy_metrics_are_not_labelled_as_ai_quality(self):
        report = build_combined_report()
        self.assertEqual(
            report["claim_evaluation"]["validation_mode"],
            "gold_copy_self_validation",
        )
        self.assertIn(
            "not a measurement of generated AI answer quality",
            "\n".join(report["known_limitations"]),
        )
        self.assertIsNone(
            report["unscored_metrics"]["actual_ai_answer_quality"]["value"]
        )


if __name__ == "__main__":
    unittest.main()
