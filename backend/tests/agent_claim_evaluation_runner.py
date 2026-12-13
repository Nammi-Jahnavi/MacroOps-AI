"""Deterministic scorer for structured claims against synthetic gold cases."""

from collections import Counter
from collections.abc import Mapping, Sequence
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from agent_claim_evaluation_dataset import (
    CLAIM_DATASET_VERSION,
    CLAIM_EVALUATION_CASES,
    ClaimClassification,
    ClaimEvaluationCase,
    ClaimEvidenceReference,
    ExpectedClaim,
)


_CLASSIFICATIONS: tuple[ClaimClassification, ...] = (
    "supported",
    "contradicted",
    "unsupported",
    "requires_clarification",
)
_SCORING_LIMITATIONS = (
    "Candidate claims must be extracted and annotated before scoring; this "
    "runner does not parse generated answer text.",
    "Claim meaning and evidence relationships are compared with the literal "
    "gold annotations and category-compatible labels; natural-language "
    "entailment is not inferred.",
)


class CandidateClaim(BaseModel):
    """A structured claim annotation supplied to the scorer."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    claim_id: str = Field(min_length=1, max_length=100)
    text: str = Field(min_length=1, max_length=1000)
    classification: ClaimClassification
    evidence: tuple[ClaimEvidenceReference, ...] = ()


def _rate(numerator: int, denominator: int) -> float | None:
    return round(numerator / denominator, 6) if denominator else None


def _f1(precision: float | None, recall: float | None) -> float | None:
    if precision is None or recall is None:
        return None
    if precision + recall == 0:
        return 0.0
    return round(2 * precision * recall / (precision + recall), 6)


def _links_signature(
    links: Sequence[ClaimEvidenceReference],
) -> Counter[tuple[str, str]]:
    return Counter((link.evidence_id, link.relationship) for link in links)


def _relationship_is_valid(claim: CandidateClaim) -> bool:
    relationships = {link.relationship for link in claim.evidence}
    if claim.classification == "supported":
        return relationships == {"supports"}
    if claim.classification == "contradicted":
        return "contradicts" in relationships
    if claim.classification == "unsupported":
        return relationships <= {"insufficient"}
    return not relationships.intersection({"supports", "contradicts"})


def _claim_report(
    expected: ExpectedClaim,
    candidates: Sequence[CandidateClaim],
    valid_evidence_ids: set[str],
) -> dict[str, Any]:
    unique_match = len(candidates) == 1
    candidate = candidates[0] if unique_match else None
    expected_links = _links_signature(expected.evidence)
    actual_links = (
        _links_signature(candidate.evidence)
        if candidate is not None
        else Counter()
    )
    evidence_ids_valid = candidate is not None and all(
        link.evidence_id in valid_evidence_ids
        for link in candidate.evidence
    )
    relationships_valid = (
        candidate is not None and _relationship_is_valid(candidate)
    )
    links_match = (
        candidate is not None and expected_links == actual_links
    )
    classification_match = (
        candidate.classification == expected.classification
        if candidate is not None
        else False
    )
    text_match = candidate is not None and candidate.text == expected.text
    exact_match = (
        candidate is not None
        and text_match
        and classification_match
        and links_match
        and evidence_ids_valid
        and relationships_valid
    )
    return {
        "claim_id": expected.claim_id,
        "expected_classification": expected.classification,
        "actual_classification": (
            candidate.classification if candidate is not None else None
        ),
        "candidate_count": len(candidates),
        "text_match": text_match,
        "classification_match": classification_match,
        "evidence_links_match": links_match,
        "evidence_ids_valid": evidence_ids_valid,
        "relationships_valid": relationships_valid,
        "exact_match": exact_match,
        "expected_evidence": [
            {"evidence_id": link.evidence_id, "relationship": link.relationship}
            for link in expected.evidence
        ],
        "actual_evidence": (
            [
                {
                    "evidence_id": link.evidence_id,
                    "relationship": link.relationship,
                }
                for link in candidate.evidence
            ]
            if candidate is not None
            else []
        ),
        "expected_text": expected.text,
        "actual_text": candidate.text if candidate is not None else None,
    }


def score_case(
    case: ClaimEvaluationCase,
    candidate_claims: Sequence[CandidateClaim],
) -> dict[str, Any]:
    """Score one scenario; claims must be pre-structured, not extracted here."""
    candidates_by_id: dict[str, list[CandidateClaim]] = {}
    for candidate in candidate_claims:
        candidates_by_id.setdefault(candidate.claim_id, []).append(candidate)

    expected_ids = {claim.claim_id for claim in case.expected_answer_claims}
    evidence_ids = {item.evidence_id for item in case.gold_evidence}
    rows = [
        _claim_report(
            expected,
            candidates_by_id.get(expected.claim_id, ()),
            evidence_ids,
        )
        for expected in case.expected_answer_claims
    ]

    category_counts = {
        category: {"true_positive": 0, "false_positive": 0, "false_negative": 0}
        for category in _CLASSIFICATIONS
    }
    for expected, row in zip(case.expected_answer_claims, rows):
        actual = row["actual_classification"]
        if row["candidate_count"] != 1:
            category_counts[expected.classification]["false_negative"] += 1
            for candidate in candidates_by_id.get(expected.claim_id, ()):
                category_counts[candidate.classification]["false_positive"] += 1
            continue
        if actual == expected.classification:
            category_counts[expected.classification]["true_positive"] += 1
        else:
            category_counts[expected.classification]["false_negative"] += 1
            category_counts[actual]["false_positive"] += 1

    duplicate_ids = [
        claim_id
        for claim_id, grouped in candidates_by_id.items()
        if len(grouped) > 1
    ]
    unexpected_ids = [
        claim_id for claim_id in candidates_by_id if claim_id not in expected_ids
    ]
    extra_claims = sum(
        len(grouped) - 1
        for claim_id, grouped in candidates_by_id.items()
        if claim_id in expected_ids and len(grouped) > 1
    ) + sum(len(candidates_by_id[claim_id]) for claim_id in unexpected_ids)

    for claim_id in unexpected_ids:
        for candidate in candidates_by_id[claim_id]:
            category_counts[candidate.classification]["false_positive"] += 1

    invalid_reference_count = sum(
        link.evidence_id not in evidence_ids
        for candidate in candidate_claims
        for link in candidate.evidence
    )
    invalid_relationship_count = sum(
        not _relationship_is_valid(candidate)
        for candidate in candidate_claims
    )

    expected_link_counter: Counter[tuple[str, str, str]] = Counter(
        (claim.claim_id, link.evidence_id, link.relationship)
        for claim in case.expected_answer_claims
        for link in claim.evidence
    )
    actual_link_counter: Counter[tuple[str, str, str]] = Counter(
        (candidate.claim_id, link.evidence_id, link.relationship)
        for candidate in candidate_claims
        for link in candidate.evidence
    )
    matched_link_count = sum(
        (expected_link_counter & actual_link_counter).values()
    )
    exact_claim_count = sum(row["exact_match"] for row in rows)
    expected_claim_count = len(case.expected_answer_claims)
    matched_classification_count = sum(
        row["classification_match"] and row["candidate_count"] == 1
        for row in rows
    )
    text_match_count = sum(
        row["text_match"] and row["candidate_count"] == 1
        for row in rows
    )
    exact_link_claim_count = sum(
        row["evidence_links_match"]
        and row["evidence_ids_valid"]
        and row["relationships_valid"]
        and row["candidate_count"] == 1
        for row in rows
    )
    actual_claim_count = len(candidate_claims)
    exact_precision = _rate(exact_claim_count, actual_claim_count)
    exact_recall = _rate(exact_claim_count, expected_claim_count)
    link_precision = _rate(matched_link_count, sum(actual_link_counter.values()))
    link_recall = _rate(matched_link_count, sum(expected_link_counter.values()))

    return {
        "case_id": case.case_id,
        "language": case.language,
        "evidence_condition": case.evidence_condition,
        "expected_claim_count": expected_claim_count,
        "actual_claim_count": actual_claim_count,
        "exact_claim_count": exact_claim_count,
        "classification_correct_count": matched_classification_count,
        "classification_accuracy": _rate(
            matched_classification_count,
            expected_claim_count,
        ),
        "text_match_count": text_match_count,
        "claim_text_accuracy": _rate(text_match_count, expected_claim_count),
        "evidence_reference_match_claim_count": exact_link_claim_count,
        "evidence_reference_accuracy": _rate(
            exact_link_claim_count,
            expected_claim_count,
        ),
        "expected_evidence_link_count": sum(expected_link_counter.values()),
        "actual_evidence_link_count": sum(actual_link_counter.values()),
        "matched_evidence_link_count": matched_link_count,
        "evidence_link_precision": link_precision,
        "evidence_link_recall": link_recall,
        "evidence_link_f1": _f1(link_precision, link_recall),
        "exact_claim_precision": exact_precision,
        "exact_claim_recall": exact_recall,
        "exact_claim_f1": _f1(exact_precision, exact_recall),
        "invalid_evidence_reference_count": invalid_reference_count,
        "invalid_relationship_count": invalid_relationship_count,
        "extra_claim_count": extra_claims,
        "missing_claim_ids": [
            claim.claim_id for claim in case.expected_answer_claims
            if claim.claim_id not in candidates_by_id
        ],
        "duplicate_claim_ids": duplicate_ids,
        "unexpected_claim_ids": unexpected_ids,
        "category_counts": category_counts,
        "category_metrics": _category_metrics(category_counts),
        "claims": rows,
    }


def _category_metrics(
    counts: Mapping[str, Mapping[str, int]],
) -> dict[str, dict[str, Any]]:
    metrics: dict[str, dict[str, Any]] = {}
    for category in _CLASSIFICATIONS:
        tp = counts[category]["true_positive"]
        fp = counts[category]["false_positive"]
        fn = counts[category]["false_negative"]
        precision = _rate(tp, tp + fp)
        recall = _rate(tp, tp + fn)
        metrics[category] = {
            "true_positive": tp,
            "false_positive": fp,
            "false_negative": fn,
            "precision": precision,
            "recall": recall,
            "f1": _f1(precision, recall),
        }
    return metrics


def _aggregate(records: Sequence[dict[str, Any]]) -> dict[str, Any]:
    category_counts = {
        category: {"true_positive": 0, "false_positive": 0, "false_negative": 0}
        for category in _CLASSIFICATIONS
    }
    for record in records:
        for category, counts in record["category_counts"].items():
            for key in ("true_positive", "false_positive", "false_negative"):
                category_counts[category][key] += counts[key]

    expected_claim_count = sum(
        record["expected_claim_count"] for record in records
    )
    actual_claim_count = sum(record["actual_claim_count"] for record in records)
    exact_claim_count = sum(record["exact_claim_count"] for record in records)
    classification_correct_count = sum(
        record["classification_correct_count"] for record in records
    )
    text_match_count = sum(record["text_match_count"] for record in records)
    reference_match_claim_count = sum(
        record["evidence_reference_match_claim_count"] for record in records
    )
    expected_links = sum(
        record["expected_evidence_link_count"] for record in records
    )
    actual_links = sum(
        record["actual_evidence_link_count"] for record in records
    )
    matched_links = sum(
        record["matched_evidence_link_count"] for record in records
    )
    link_precision = _rate(matched_links, actual_links)
    link_recall = _rate(matched_links, expected_links)
    exact_precision = _rate(exact_claim_count, actual_claim_count)
    exact_recall = _rate(exact_claim_count, expected_claim_count)
    link_f1 = _f1(link_precision, link_recall)
    exact_f1 = _f1(exact_precision, exact_recall)
    return {
        "case_count": len(records),
        "expected_claim_count": expected_claim_count,
        "actual_claim_count": actual_claim_count,
        "exact_claim_count": exact_claim_count,
        "classification_accuracy": _rate(
            classification_correct_count,
            expected_claim_count,
        ),
        "claim_text_accuracy": _rate(text_match_count, expected_claim_count),
        "evidence_reference_accuracy": _rate(
            reference_match_claim_count,
            expected_claim_count,
        ),
        "exact_claim_precision": exact_precision,
        "exact_claim_recall": exact_recall,
        "exact_claim_f1": exact_f1,
        "evidence_link_precision": link_precision,
        "evidence_link_recall": link_recall,
        "evidence_link_f1": link_f1,
        "invalid_evidence_reference_count": sum(
            record["invalid_evidence_reference_count"] for record in records
        ),
        "invalid_relationship_count": sum(
            record["invalid_relationship_count"] for record in records
        ),
        "extra_claim_count": sum(record["extra_claim_count"] for record in records),
        "missing_claim_count": sum(
            len(record["missing_claim_ids"]) for record in records
        ),
        "duplicate_claim_id_count": sum(
            len(record["duplicate_claim_ids"]) for record in records
        ),
        "category_metrics": _category_metrics(category_counts),
    }


def score_dataset(
    candidate_claims_by_case: Mapping[str, Sequence[CandidateClaim]],
    *,
    cases: Sequence[ClaimEvaluationCase] = CLAIM_EVALUATION_CASES,
) -> dict[str, Any]:
    """Score structured candidate claims against the claim-level gold dataset."""
    reports = [
        score_case(case, candidate_claims_by_case.get(case.case_id, ()))
        for case in cases
    ]
    expected_case_ids = {case.case_id for case in cases}
    unexpected_case_ids = sorted(
        case_id
        for case_id in candidate_claims_by_case
        if case_id not in expected_case_ids
    )
    unexpected_claim_count = sum(
        len(candidate_claims_by_case[case_id])
        for case_id in unexpected_case_ids
    )
    unexpected_category_counts = Counter(
        claim.classification
        for case_id in unexpected_case_ids
        for claim in candidate_claims_by_case[case_id]
    )
    summary = _aggregate(reports)
    if unexpected_case_ids:
        summary["actual_claim_count"] += unexpected_claim_count
        summary["extra_claim_count"] += unexpected_claim_count
        unexpected_links = [
            link
            for case_id in unexpected_case_ids
            for claim in candidate_claims_by_case[case_id]
            for link in claim.evidence
        ]
        summary["actual_evidence_link_count"] += len(unexpected_links)
        summary["invalid_evidence_reference_count"] += len(unexpected_links)
        summary["invalid_relationship_count"] += sum(
            not _relationship_is_valid(claim)
            for case_id in unexpected_case_ids
            for claim in candidate_claims_by_case[case_id]
        )
        for category, count in unexpected_category_counts.items():
            summary["category_metrics"][category]["false_positive"] += count
            tp = summary["category_metrics"][category]["true_positive"]
            fp = summary["category_metrics"][category]["false_positive"]
            fn = summary["category_metrics"][category]["false_negative"]
            precision = _rate(tp, tp + fp)
            recall = _rate(tp, tp + fn)
            summary["category_metrics"][category]["precision"] = precision
            summary["category_metrics"][category]["recall"] = recall
            summary["category_metrics"][category]["f1"] = _f1(
                precision,
                recall,
            )
        summary["exact_claim_precision"] = _rate(
            summary["exact_claim_count"],
            summary["actual_claim_count"],
        )
        summary["exact_claim_f1"] = _f1(
            summary["exact_claim_precision"],
            summary["exact_claim_recall"],
        )
        link_precision = _rate(
            summary["matched_evidence_link_count"],
            summary["actual_evidence_link_count"],
        )
        link_recall = _rate(
            summary["matched_evidence_link_count"],
            summary["expected_evidence_link_count"],
        )
        summary["evidence_link_precision"] = link_precision
        summary["evidence_link_recall"] = link_recall
        summary["evidence_link_f1"] = _f1(link_precision, link_recall)

    conditions = sorted({case.evidence_condition for case in cases})
    return {
        "dataset_version": CLAIM_DATASET_VERSION,
        "scoring_mode": "deterministic_structured_claim_comparison",
        "known_limitations": list(_SCORING_LIMITATIONS),
        "summary": summary,
        "by_evidence_condition": {
            condition: _aggregate([
                report for report in reports
                if report["evidence_condition"] == condition
            ])
            for condition in conditions
        },
        "unexpected_case_ids": unexpected_case_ids,
        "cases": reports,
    }
