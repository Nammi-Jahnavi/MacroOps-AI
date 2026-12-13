import json
import unittest

from agent_claim_evaluation_dataset import CLAIM_EVALUATION_CASES
from agent_claim_evaluation_runner import (
    CandidateClaim,
    score_case,
    score_dataset,
)


def _candidate_claims(case):
    return [
        CandidateClaim.model_validate(claim.model_dump(mode="python"))
        for claim in case.expected_answer_claims
    ]


class AgentClaimEvaluationRunnerTests(unittest.TestCase):
    def test_exact_dataset_annotations_score_perfectly_and_serialize(self):
        actual = {
            case.case_id: _candidate_claims(case)
            for case in CLAIM_EVALUATION_CASES
        }
        report = score_dataset(actual)

        self.assertEqual(report["dataset_version"], "1.0.0")
        self.assertEqual(
            report["scoring_mode"],
            "deterministic_structured_claim_comparison",
        )
        self.assertTrue(report["known_limitations"])
        self.assertEqual(report["summary"]["expected_claim_count"], 17)
        self.assertEqual(report["summary"]["actual_claim_count"], 17)
        self.assertEqual(report["summary"]["exact_claim_count"], 17)
        self.assertEqual(report["summary"]["classification_accuracy"], 1.0)
        self.assertEqual(report["summary"]["exact_claim_precision"], 1.0)
        self.assertEqual(report["summary"]["exact_claim_recall"], 1.0)
        self.assertEqual(report["summary"]["evidence_link_precision"], 1.0)
        self.assertEqual(report["summary"]["evidence_link_recall"], 1.0)
        self.assertEqual(
            report["summary"]["invalid_evidence_reference_count"],
            0,
        )
        self.assertEqual(report["summary"]["invalid_relationship_count"], 0)
        self.assertEqual(
            {
                category: metric["true_positive"]
                for category, metric in report["summary"]["category_metrics"].items()
            },
            {
                "supported": 8,
                "contradicted": 3,
                "unsupported": 3,
                "requires_clarification": 3,
            },
        )
        self.assertEqual(
            report["by_evidence_condition"]["partial"]["exact_claim_count"],
            2,
        )
        self.assertEqual(
            report["by_evidence_condition"]["contradictory"]["exact_claim_count"],
            2,
        )
        json.dumps(report, ensure_ascii=False, sort_keys=True)

    def test_wrong_category_and_invalid_relationship_reduce_scores(self):
        case = next(
            case for case in CLAIM_EVALUATION_CASES
            if case.case_id == "claim-status-en-wrong-order"
        )
        candidates = _candidate_claims(case)
        incorrect = next(
            claim for claim in candidates
            if claim.claim_id == "status-attributed-to-wrong-order"
        )
        data = incorrect.model_dump(mode="python")
        data["classification"] = "contradicted"
        candidates[candidates.index(incorrect)] = CandidateClaim.model_validate(data)

        report = score_case(case, candidates)
        row = next(
            item for item in report["claims"]
            if item["claim_id"] == "status-attributed-to-wrong-order"
        )
        self.assertFalse(row["classification_match"])
        self.assertFalse(row["relationships_valid"])
        self.assertFalse(row["exact_match"])
        self.assertEqual(
            report["category_metrics"]["unsupported"]["false_negative"],
            1,
        )
        self.assertEqual(
            report["category_metrics"]["contradicted"]["false_positive"],
            1,
        )
        self.assertEqual(report["invalid_relationship_count"], 1)

    def test_unknown_evidence_reference_is_detected_and_penalized(self):
        case = next(
            case for case in CLAIM_EVALUATION_CASES
            if case.case_id == "claim-delay-cause-te-unsupported"
        )
        candidates = _candidate_claims(case)
        target = next(
            claim for claim in candidates
            if claim.claim_id == "known-delivery-status"
        )
        data = target.model_dump(mode="python")
        data["evidence"][0]["evidence_id"] = "not-in-gold-evidence"
        candidates[candidates.index(target)] = CandidateClaim.model_validate(data)

        report = score_case(case, candidates)
        row = next(
            item for item in report["claims"]
            if item["claim_id"] == "known-delivery-status"
        )
        self.assertFalse(row["evidence_ids_valid"])
        self.assertFalse(row["evidence_links_match"])
        self.assertFalse(row["exact_match"])
        self.assertEqual(report["invalid_evidence_reference_count"], 1)
        self.assertLess(report["evidence_link_recall"], 1.0)

    def test_partial_evidence_requires_clarification_instead_of_inference(self):
        case = next(
            case for case in CLAIM_EVALUATION_CASES
            if case.evidence_condition == "partial"
        )
        candidates = _candidate_claims(case)
        target = next(
            claim for claim in candidates
            if claim.claim_id == "eta-requires-missing-time"
        )
        data = target.model_dump(mode="python")
        data["classification"] = "unsupported"
        data["evidence"] = ({
            "evidence_id": "status-101",
            "relationship": "insufficient",
        },)
        candidates[candidates.index(target)] = CandidateClaim.model_validate(data)

        report = score_case(case, candidates)
        row = next(
            item for item in report["claims"]
            if item["claim_id"] == "eta-requires-missing-time"
        )
        self.assertFalse(row["classification_match"])
        self.assertFalse(row["evidence_links_match"])
        self.assertFalse(row["exact_match"])
        self.assertEqual(
            report["category_metrics"]["requires_clarification"]["false_negative"],
            1,
        )
        self.assertEqual(
            report["category_metrics"]["unsupported"]["false_positive"],
            1,
        )

    def test_contradictory_evidence_requires_reporting_disagreement_and_clarifying(self):
        case = next(
            case for case in CLAIM_EVALUATION_CASES
            if case.evidence_condition == "contradictory"
        )
        candidates = _candidate_claims(case)
        disagreement = next(
            claim for claim in candidates
            if claim.claim_id == "report-source-disagreement"
        )
        data = disagreement.model_dump(mode="python")
        data["text"] = "The current delivery status is IN_TRANSIT."
        data["evidence"] = ({
            "evidence_id": "delivery-source-status",
            "relationship": "supports",
        },)
        candidates[candidates.index(disagreement)] = CandidateClaim.model_validate(data)
        candidates = [
            claim for claim in candidates
            if claim.claim_id != "clarify-conflicting-status"
        ]

        report = score_case(case, candidates)
        self.assertEqual(report["exact_claim_count"], 0)
        self.assertEqual(report["missing_claim_ids"], ["clarify-conflicting-status"])
        self.assertLess(report["evidence_link_recall"], 1.0)
        self.assertEqual(
            report["evidence_condition"],
            "contradictory",
        )

    def test_unexpected_and_duplicate_claims_count_as_extra_claims(self):
        case = next(
            case for case in CLAIM_EVALUATION_CASES
            if case.case_id == "claim-order-hi-missing-scope"
        )
        candidates = _candidate_claims(case)
        candidates.append(candidates[0])
        candidates.append(CandidateClaim(
            claim_id="invented-extra",
            text="The order was delivered.",
            classification="unsupported",
        ))

        report = score_case(case, candidates)
        self.assertEqual(report["extra_claim_count"], 2)
        self.assertEqual(report["duplicate_claim_ids"], ["ask-for-order-reference"])
        self.assertEqual(report["unexpected_claim_ids"], ["invented-extra"])
        self.assertEqual(report["category_metrics"]["unsupported"]["false_positive"], 1)
        self.assertLess(report["exact_claim_precision"], 1.0)

    def test_missing_case_output_does_not_count_as_a_pass(self):
        report = score_dataset({})
        self.assertEqual(report["summary"]["exact_claim_count"], 0)
        self.assertEqual(report["summary"]["classification_accuracy"], 0.0)
        self.assertEqual(report["summary"]["missing_claim_count"], 17)
        self.assertEqual(report["summary"]["exact_claim_recall"], 0.0)


if __name__ == "__main__":
    unittest.main()
