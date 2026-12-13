"""Combine deterministic routing and claim-grounding evaluation reports."""

import json
from collections.abc import Sequence
from typing import Any

from agent_claim_evaluation_dataset import CLAIM_EVALUATION_CASES
from agent_claim_evaluation_runner import CandidateClaim, score_dataset
from agent_evaluation_runner import run_evaluation


_CLAIM_QUALITY_LIMITATION = (
    "Claim candidates are copied from the gold annotations to validate scorer "
    "behavior. Claim metrics are not a measurement of generated AI answer quality."
)
_ANSWER_QUALITY_UNSCORED_REASON = (
    "No AI answer generation or claim extraction is performed; this report "
    "uses gold-copy annotations solely for deterministic scorer validation."
)


def _gold_copy_claims() -> dict[str, list[CandidateClaim]]:
    return {
        case.case_id: [
            CandidateClaim.model_validate(claim.model_dump(mode="python"))
            for claim in case.expected_answer_claims
        ]
        for case in CLAIM_EVALUATION_CASES
    }


def _unique(values: Sequence[str]) -> list[str]:
    return list(dict.fromkeys(values))


def _null_metrics(value: Any, path: str = "") -> list[dict[str, Any]]:
    metrics: list[dict[str, Any]] = []
    if not isinstance(value, dict):
        return metrics
    if value.get("value", object()) is None:
        total = value.get("total")
        reason = value.get("reason")
        if reason is None:
            reason = (
                "No applicable items; the metric denominator is zero."
                if total == 0
                else "This metric is not scored by the evaluation."
            )
        metrics.append({
            "metric": path,
            "value": None,
            "status": value.get("status", "unscored"),
            "reason": reason,
        })
    for key, child in value.items():
        if key == "cases":
            continue
        child_path = f"{path}.{key}" if path else key
        metrics.extend(_null_metrics(child, child_path))
    return metrics


def build_combined_report() -> dict[str, Any]:
    """Run both synthetic evaluations and return a JSON-serializable report."""
    routing_report = run_evaluation()
    claim_report = score_dataset(_gold_copy_claims())
    routing_metrics = routing_report["summary"]
    claim_metrics = claim_report["summary"]
    limitations = _unique([
        *routing_report["known_limitations"],
        *claim_report["known_limitations"],
        _CLAIM_QUALITY_LIMITATION,
    ])

    return {
        "report_version": "1.0.0",
        "data_provenance": {
            "synthetic_data_only": True,
            "live_database_calls": 0,
            "gemini_calls": 0,
            "routing_execution_mode": routing_report["execution_mode"],
            "claim_input_mode": "gold_copy_self_validation",
        },
        "routing_evaluation": routing_report,
        "claim_evaluation": {
            "validation_mode": "gold_copy_self_validation",
            "actual_ai_answer_quality": {
                "value": None,
                "status": "unscored",
                "reason": _ANSWER_QUALITY_UNSCORED_REASON,
            },
            "report": claim_report,
        },
        "combined_metrics": {
            "routing_case_count": routing_metrics["case_count"],
            "routing_accuracy": routing_metrics["routing_accuracy"],
            "tool_call_accuracy": routing_metrics["tool_call_accuracy"],
            "evidence_recall": routing_metrics["evidence_recall"],
            "evidence_precision": routing_metrics["evidence_precision"],
            "routing_unsupported_claim_rate": (
                routing_metrics["unsupported_claim_rate"]
            ),
            "claim_scenario_count": claim_metrics["case_count"],
            "claim_count": claim_metrics["expected_claim_count"],
            "claim_classification_accuracy": (
                claim_metrics["classification_accuracy"]
            ),
            "claim_category_metrics": claim_metrics["category_metrics"],
            "exact_claim_precision": claim_metrics["exact_claim_precision"],
            "exact_claim_recall": claim_metrics["exact_claim_recall"],
            "exact_claim_f1": claim_metrics["exact_claim_f1"],
            "evidence_link_precision": claim_metrics["evidence_link_precision"],
            "evidence_link_recall": claim_metrics["evidence_link_recall"],
            "evidence_link_f1": claim_metrics["evidence_link_f1"],
        },
        "unscored_metrics": {
            "routing_evidence_precision": routing_metrics["evidence_precision"],
            "routing_unsupported_claim_rate": (
                routing_metrics["unsupported_claim_rate"]
            ),
            "actual_ai_answer_quality": {
                "value": None,
                "status": "unscored",
                "reason": _ANSWER_QUALITY_UNSCORED_REASON,
            },
            "aggregate_null_metrics": [
                *_null_metrics(routing_report, "routing_evaluation"),
                *_null_metrics(claim_report, "claim_evaluation"),
                {
                    "metric": "claim_evaluation.actual_ai_answer_quality",
                    "value": None,
                    "status": "unscored",
                    "reason": _ANSWER_QUALITY_UNSCORED_REASON,
                },
            ],
        },
        "known_limitations": limitations,
    }


def main() -> None:
    print(json.dumps(
        build_combined_report(),
        ensure_ascii=False,
        indent=2,
        sort_keys=True,
    ))


if __name__ == "__main__":
    main()
