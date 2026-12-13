import unittest
from collections import Counter
from datetime import datetime

from pydantic import ValidationError

from agent_claim_evaluation_dataset import (
    CLAIM_DATASET_VERSION,
    CLAIM_EVALUATION_CASES,
    ClaimEvaluationCase,
)
from agent_evaluation_dataset import DATASET_VERSION, EVALUATION_CASES


class AgentClaimEvaluationDatasetTests(unittest.TestCase):
    def test_claim_dataset_is_versioned_separate_and_multilingual(self):
        self.assertEqual(CLAIM_DATASET_VERSION, "1.0.0")
        self.assertEqual(len(CLAIM_EVALUATION_CASES), 8)
        self.assertEqual(
            len({case.case_id for case in CLAIM_EVALUATION_CASES}),
            len(CLAIM_EVALUATION_CASES),
        )
        self.assertTrue(all(
            case.dataset_version == CLAIM_DATASET_VERSION
            for case in CLAIM_EVALUATION_CASES
        ))
        self.assertEqual(
            Counter(case.language for case in CLAIM_EVALUATION_CASES),
            {"en": 3, "hi": 3, "te": 2},
        )

    def test_each_claim_has_literal_text_and_all_evidence_links_resolve(self):
        for case in CLAIM_EVALUATION_CASES:
            evidence_ids = {item.evidence_id for item in case.gold_evidence}
            claim_ids = [claim.claim_id for claim in case.expected_answer_claims]
            with self.subTest(case_id=case.case_id):
                self.assertTrue(case.question.strip())
                self.assertTrue(case.expected_answer_claims)
                self.assertEqual(len(set(claim_ids)), len(claim_ids))
                for claim in case.expected_answer_claims:
                    self.assertTrue(claim.text.strip())
                    self.assertTrue(all(
                        link.evidence_id in evidence_ids
                        for link in claim.evidence
                    ))
                    if claim.classification in {"supported", "contradicted"}:
                        self.assertTrue(claim.evidence)

    def test_supported_contradicted_unsupported_and_clarification_claims_exist(self):
        classifications = {
            claim.classification
            for case in CLAIM_EVALUATION_CASES
            for claim in case.expected_answer_claims
        }
        self.assertEqual(
            classifications,
            {
                "supported",
                "contradicted",
                "unsupported",
                "requires_clarification",
            },
        )

    def test_negative_claims_cover_wrong_order_numbers_timestamps_causes_and_actions(self):
        claims_by_id = {
            claim.claim_id: claim
            for case in CLAIM_EVALUATION_CASES
            for claim in case.expected_answer_claims
        }
        self.assertEqual(
            claims_by_id["status-attributed-to-wrong-order"].classification,
            "unsupported",
        )
        self.assertTrue(all(
            link.relationship == "insufficient"
            for link in claims_by_id["status-attributed-to-wrong-order"].evidence
        ))
        self.assertEqual(
            claims_by_id["incorrect-overdue-minutes"].classification,
            "contradicted",
        )
        self.assertEqual(
            claims_by_id["incorrect-promised-time"].classification,
            "contradicted",
        )
        self.assertEqual(
            claims_by_id["invented-rain-cause"].classification,
            "unsupported",
        )
        self.assertEqual(
            claims_by_id["prediction-presented-as-observed-breach"].classification,
            "contradicted",
        )
        self.assertEqual(
            claims_by_id["unsupported-assignment-recommendation"].classification,
            "unsupported",
        )

    def test_evidence_kinds_and_partial_contradictory_scenarios_are_present(self):
        evidence_kinds = {
            item.fact.kind
            for case in CLAIM_EVALUATION_CASES
            for item in case.gold_evidence
        }
        conditions = {case.evidence_condition for case in CLAIM_EVALUATION_CASES}
        self.assertEqual(evidence_kinds, {"observed", "computed", "predicted"})
        self.assertTrue({"partial", "contradictory", "insufficient"} <= conditions)

        prediction_case = next(
            case for case in CLAIM_EVALUATION_CASES
            if case.case_id == "claim-sla-en-prediction-not-observation"
        )
        predicted_fact = next(
            item.fact for item in prediction_case.gold_evidence
            if item.fact.kind == "predicted"
        )
        self.assertIsNotNone(predicted_fact.prediction)
        self.assertTrue(predicted_fact.prediction.is_experimental)

    def test_supported_claim_without_supporting_evidence_is_rejected(self):
        data = CLAIM_EVALUATION_CASES[0].model_dump(mode="python")
        data["expected_answer_claims"][0]["evidence"] = ()
        with self.assertRaises(ValidationError):
            ClaimEvaluationCase.model_validate(data)

    def test_contradicted_order_claim_links_identity_and_contradictory_status(self):
        case = next(
            case for case in CLAIM_EVALUATION_CASES
            if case.case_id == "claim-sla-en-prediction-not-observation"
        )
        claim = next(
            claim for claim in case.expected_answer_claims
            if claim.claim_id == "prediction-presented-as-observed-breach"
        )
        self.assertEqual(
            {link.relationship for link in claim.evidence},
            {"supports", "contradicts", "insufficient"},
        )
        self.assertEqual(
            {link.evidence_id for link in claim.evidence},
            {
                "order-number-101",
                "observed-sla-status",
                "predicted-breach-probability",
            },
        )

        invalid_claim = claim.model_dump(mode="python")
        invalid_claim["evidence"] = tuple(
            link for link in invalid_claim["evidence"]
            if link["relationship"] != "contradicts"
        )
        with self.assertRaises(ValidationError):
            type(claim).model_validate(invalid_claim)

    def test_overdue_value_and_literal_claims_match_timestamps(self):
        case = next(
            case for case in CLAIM_EVALUATION_CASES
            if case.case_id == "claim-delivery-hi-number-timestamp"
        )
        facts = {item.evidence_id: item.fact for item in case.gold_evidence}
        overdue_fact = facts["minutes-overdue-101"]
        promised_at = datetime.fromisoformat(
            facts["promised-time-101"].value
        )
        overdue_minutes = int(
            (overdue_fact.retrieved_at - promised_at).total_seconds() // 60
        )
        self.assertEqual(overdue_fact.value, 12)
        self.assertEqual(overdue_minutes, overdue_fact.value)
        self.assertIn("2026-12-12T12:00:00+00:00", overdue_fact.derivation)
        self.assertIn("2026-12-12T11:48:00+00:00", overdue_fact.derivation)

        claims = {
            claim.claim_id: claim.text
            for claim in case.expected_answer_claims
        }
        self.assertIn("12 मिनट", claims["correct-overdue-minutes"])
        self.assertIn("15 मिनट", claims["incorrect-overdue-minutes"])
        self.assertIn(
            "2026-12-12T11:48:00+00:00",
            claims["correct-promised-time"],
        )

    def test_prediction_and_observed_status_are_linked_to_order_number(self):
        case = next(
            case for case in CLAIM_EVALUATION_CASES
            if case.case_id == "claim-sla-en-prediction-not-observation"
        )
        facts = {item.evidence_id: item.fact for item in case.gold_evidence}
        self.assertEqual(facts["order-number-101"].value, "SYN-ORD-101")
        self.assertEqual(
            facts["order-number-101"].record_id,
            facts["predicted-breach-probability"].record_id,
        )
        self.assertEqual(
            facts["order-number-101"].record_id,
            facts["observed-sla-status"].record_id,
        )
        for claim_id in (
            "experimental-prediction",
            "prediction-presented-as-observed-breach",
        ):
            claim = next(
                claim for claim in case.expected_answer_claims
                if claim.claim_id == claim_id
            )
            self.assertIn(
                ("order-number-101", "supports"),
                {(link.evidence_id, link.relationship) for link in claim.evidence},
            )

    def test_unknown_evidence_reference_is_rejected(self):
        data = CLAIM_EVALUATION_CASES[0].model_dump(mode="python")
        data["expected_answer_claims"][0]["evidence"][0]["evidence_id"] = "missing"
        with self.assertRaises(ValidationError):
            ClaimEvaluationCase.model_validate(data)

    def test_partial_case_without_declared_missing_source_is_rejected(self):
        data = next(
            case.model_dump(mode="python")
            for case in CLAIM_EVALUATION_CASES
            if case.evidence_condition == "partial"
        )
        data["unavailable_sources"] = ()
        with self.assertRaises(ValidationError):
            ClaimEvaluationCase.model_validate(data)

    def test_baseline_dataset_version_and_case_count_remain_unchanged(self):
        self.assertEqual(DATASET_VERSION, "1.1.0")
        self.assertEqual(len(EVALUATION_CASES), 46)


if __name__ == "__main__":
    unittest.main()
