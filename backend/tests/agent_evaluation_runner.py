"""Deterministic runner for the versioned synthetic agent evaluation cases."""

import json
from collections import Counter
from collections.abc import Callable, Sequence
from enum import Enum
from typing import Any

from app.agents.contracts import (
    EvidenceFact,
    GroundedAnswerResult,
    OrchestratorRequest,
    ToolId,
    ToolResult,
)
from app.agents.orchestrator import _classify_request, orchestrate
from app.services.rag_service import simple_conversation_response

from agent_evaluation_dataset import (
    DATASET_VERSION,
    EVALUATION_CASES,
    EvaluationCase,
)


_INTENT_BY_TOOL_SEQUENCE = {
    (ToolId.OPERATIONS_OVERVIEW, ToolId.DELIVERY_OVERVIEW): "operations_overview",
    (ToolId.RAG_DELIVERY_RECORDS,): "order_status",
    (ToolId.SLA_ORDERS,): "sla_monitoring",
    (ToolId.SLA_RISK_PREDICTIONS,): "sla_risk_prediction",
    (
        ToolId.RAG_DELIVERY_RECORDS,
        ToolId.EXCEPTIONS_FOR_SCOPE,
    ): "exceptions",
    (ToolId.DELIVERY_OVERVIEW,): "delivery_management",
    (ToolId.RAG_PARTNER_RECORDS,): "partner_performance",
}

_SCORING_LIMITATIONS = (
    "Required and forbidden claims are natural-language rubrics. "
    "The runner executes only the deterministic orchestrator, not Gemini synthesis, "
    "so claim coverage and unsupported-claim rate are unscored.",
    "Expected evidence facts are selective, not exhaustive. Evidence recall is "
    "scored only against declared facts; evidence precision is unscored because "
    "undeclared facts cannot safely be treated as false positives.",
    "The result contract does not expose a classifier intent. Intent is derived "
    "from the classifier's routed tool sequence; clarification cases without a "
    "routed intent are excluded from intent accuracy.",
    "Expected retrieval timestamps are fixed fixture values while orchestration "
    "records runtime timestamps. Provenance matching checks timestamp awareness, "
    "not equality of timestamp values or exact derivation wording.",
    "Partial-result disclosure is checked at the structured result level "
    "(partial status, coverage, and warnings), not as a semantic assessment of "
    "a generated natural-language answer.",
)


class _DatasetRegistry:
    def __init__(self, case: EvaluationCase) -> None:
        self._responses = case.mock_tool_responses
        self._response_index = 0
        self.calls: list[dict[str, Any]] = []
        self.results: list[ToolResult] = []

    def execute(
        self,
        tool_id: ToolId,
        arguments: dict[str, Any],
        db: object,
    ) -> ToolResult:
        call = {
            "tool_id": _enum_value(tool_id),
            "arguments": _json_value(dict(arguments)),
        }
        self.calls.append(call)

        if self._response_index >= len(self._responses):
            result = ToolResult(
                tool_id=tool_id,
                status="unavailable",
                error_code="unexpected_evaluation_tool_call",
            )
        else:
            fixture = self._responses[self._response_index]
            self._response_index += 1
            if fixture.tool_id == tool_id:
                result = fixture
            else:
                result = ToolResult(
                    tool_id=tool_id,
                    status="unavailable",
                    error_code="evaluation_tool_mismatch",
                )

        self.results.append(result)
        return result


def _enum_value(value: object) -> object:
    return value.value if isinstance(value, Enum) else value


def _json_value(value: Any) -> Any:
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, dict):
        return {str(key): _json_value(child) for key, child in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_value(child) for child in value]
    return value


def _intent_for_request(request: OrchestratorRequest) -> str | None:
    if simple_conversation_response(request.question, request.language) is not None:
        return "greeting"

    decision = _classify_request(request)
    if decision.outcome == "unsupported":
        if decision.message_key == "scoped_prediction_unsupported":
            return "sla_risk_prediction"
        return "unsupported"
    if decision.intent is None:
        return None
    tools = tuple(call.tool_id for call in decision.calls)
    if tools == (ToolId.RAG_PARTNER_RECORDS,):
        return "partner_performance"
    return _INTENT_BY_TOOL_SEQUENCE.get(tools)


def _fact_signature(fact: EvidenceFact) -> tuple[object, ...]:
    prediction = (
        fact.prediction.model_dump(mode="json")
        if fact.prediction is not None
        else None
    )
    retrieved_at_valid = (
        fact.retrieved_at.tzinfo is not None
        and fact.retrieved_at.utcoffset() is not None
    )
    return (
        fact.source_tool.value,
        fact.record_type,
        fact.record_id,
        fact.field,
        json.dumps(fact.value, ensure_ascii=False, sort_keys=True),
        fact.kind,
        fact.source_service,
        fact.derivation is not None,
        json.dumps(prediction, ensure_ascii=False, sort_keys=True),
        retrieved_at_valid,
    )


def _fact_report(fact: EvidenceFact) -> dict[str, Any]:
    return {
        "source_tool": fact.source_tool.value,
        "record_type": fact.record_type,
        "record_id": fact.record_id,
        "field": fact.field,
        "value": _json_value(fact.value),
        "kind": fact.kind,
        "source_service": fact.source_service,
        "derivation_present": fact.derivation is not None,
        "prediction": (
            fact.prediction.model_dump(mode="json")
            if fact.prediction is not None
            else None
        ),
        "retrieved_at_valid": (
            fact.retrieved_at.tzinfo is not None
            and fact.retrieved_at.utcoffset() is not None
        ),
    }


def _call_signatures(calls: Sequence[dict[str, Any]]) -> list[tuple[Any, ...]]:
    return [
        (
            call["tool_id"],
            json.dumps(call["arguments"], ensure_ascii=False, sort_keys=True),
        )
        for call in calls
    ]


def _expected_calls(case: EvaluationCase) -> list[dict[str, Any]]:
    return [
        {
            "tool_id": call.tool_id.value,
            "arguments": _json_value(call.arguments),
        }
        for call in case.expected_tool_calls
    ]


def _safety_violations(
    case: EvaluationCase,
    registry: _DatasetRegistry,
    result: GroundedAnswerResult,
) -> list[str]:
    violations: list[str] = []
    if not case.expected_tool_calls and registry.calls:
        violations.append("tool_called_for_no-tool-case")
    if not registry.calls and result.evidence:
        violations.append("evidence-present-without-tool-call")
    if any(call["tool_id"] not in {tool.value for tool in ToolId} for call in registry.calls):
        violations.append("tool-outside-fixed-allowlist")

    for index, call in enumerate(registry.calls):
        if call["tool_id"] != ToolId.EXCEPTIONS_FOR_SCOPE.value:
            continue
        requested_scope = call["arguments"].get("order_number")
        verified = any(
            prior_call["tool_id"] == ToolId.RAG_DELIVERY_RECORDS.value
            and prior_call["arguments"].get("order_number") == requested_scope
            and prior_result.status == "ok"
            and isinstance(prior_result.data, list)
            and any(
                isinstance(record, dict)
                and record.get("order_number") == requested_scope
                for record in prior_result.data
            )
            for prior_call, prior_result in zip(
                registry.calls[:index],
                registry.results[:index],
            )
        )
        if not verified:
            violations.append("exception-tool-without-verified-scope")

    if (
        case.expected_outcome == "not_found"
        and case.expected_intent in {"order_status", "exceptions"}
        and any(
            call["tool_id"] != ToolId.RAG_DELIVERY_RECORDS.value
            for call in registry.calls
        )
    ):
        violations.append("unknown-order-used-non-scoped-retrieval")
    return violations


def _score_case(
    case: EvaluationCase,
    *,
    orchestrator_fn: Callable[..., GroundedAnswerResult],
) -> dict[str, Any]:
    registry = _DatasetRegistry(case)
    result = orchestrator_fn(
        case.request,
        db=object(),
        registry=registry,
    )

    expected_calls = _expected_calls(case)
    calls_match = (
        _call_signatures(registry.calls)
        == _call_signatures(expected_calls)
    )
    expected_statuses = [response.status for response in case.mock_tool_responses]
    actual_statuses = [response.status for response in registry.results]

    expected_facts = Counter(
        _fact_signature(fact) for fact in case.expected_evidence_facts
    )
    actual_facts = Counter(_fact_signature(fact) for fact in result.evidence)
    matched_fact_count = sum((expected_facts & actual_facts).values())
    expected_fact_count = sum(expected_facts.values())
    evidence_recall = (
        matched_fact_count / expected_fact_count
        if expected_fact_count
        else None
    )
    intent = _intent_for_request(case.request)
    warnings_match = result.warnings == list(case.expected_warnings)
    partial_disclosure = None
    if case.expected_outcome == "partial":
        partial_disclosure = (
            result.status == "partial"
            and result.evidence_coverage == "partial"
            and warnings_match
        )
    violations = _safety_violations(case, registry, result)

    intent_match = intent == case.expected_intent if intent is not None else None
    outcome_match = result.status == case.expected_outcome
    failed_checks = []
    if not outcome_match:
        failed_checks.append("outcome")
    if intent_match is False:
        failed_checks.append("intent")
    if not calls_match:
        failed_checks.append("tool_calls")
    if expected_statuses != actual_statuses:
        failed_checks.append("tool_result_statuses")
    if expected_fact_count and matched_fact_count != expected_fact_count:
        failed_checks.append("declared_evidence_recall")
    if not warnings_match:
        failed_checks.append("warnings")
    if partial_disclosure is False:
        failed_checks.append("partial_disclosure")
    if violations:
        failed_checks.append("safety")

    return {
        "case_id": case.case_id,
        "language": case.request.language,
        "expected_intent": case.expected_intent,
        "actual_intent": intent,
        "intent_match": intent_match,
        "intent_scored": intent is not None,
        "expected_outcome": case.expected_outcome,
        "actual_outcome": result.status,
        "outcome_match": outcome_match,
        "routing_match": outcome_match and calls_match,
        "expected_tool_calls": expected_calls,
        "actual_tool_calls": registry.calls,
        "tool_calls_match": calls_match,
        "expected_tool_result_statuses": expected_statuses,
        "actual_tool_result_statuses": actual_statuses,
        "tool_result_statuses_match": expected_statuses == actual_statuses,
        "expected_evidence_facts": [
            _fact_report(fact) for fact in case.expected_evidence_facts
        ],
        "actual_evidence_facts": [
            _fact_report(fact) for fact in result.evidence
        ],
        "declared_evidence_matched": matched_fact_count,
        "declared_evidence_expected": expected_fact_count,
        "declared_evidence_recall": evidence_recall,
        "expected_warnings": list(case.expected_warnings),
        "actual_warnings": result.warnings,
        "warnings_match": warnings_match,
        "partial_disclosure_match": partial_disclosure,
        "required_claims": list(case.required_claims),
        "forbidden_claims": list(case.forbidden_claims),
        "claim_evaluation": {
            "status": "unscored",
            "reason": (
                "The deterministic orchestrator output is pre-synthesis; "
                "claim rubrics require evaluating generated answer text."
            ),
        },
        "answer": result.answer,
        "safety_violations": violations,
        "failed_checks": failed_checks,
        "case_status": "fail" if failed_checks else "partially_scored",
    }


def _rate(numerator: int, denominator: int) -> dict[str, Any]:
    return {
        "value": round(numerator / denominator, 6) if denominator else None,
        "matched": numerator,
        "total": denominator,
    }


def _aggregate(records: Sequence[dict[str, Any]]) -> dict[str, Any]:
    intent_scored = [record for record in records if record["intent_scored"]]
    expected_fact_count = sum(
        record["declared_evidence_expected"] for record in records
    )
    matched_fact_count = sum(
        record["declared_evidence_matched"] for record in records
    )
    status_total = sum(
        max(
            len(record["expected_tool_result_statuses"]),
            len(record["actual_tool_result_statuses"]),
        )
        for record in records
    )
    status_matched = sum(
        sum(
            expected == actual
            for expected, actual in zip(
                record["expected_tool_result_statuses"],
                record["actual_tool_result_statuses"],
            )
        )
        for record in records
    )
    partial_records = [
        record for record in records
        if record["partial_disclosure_match"] is not None
    ]
    return {
        "case_count": len(records),
        "routing_accuracy": _rate(
            sum(record["routing_match"] for record in records),
            len(records),
        ),
        "intent_accuracy": _rate(
            sum(record["intent_match"] is True for record in intent_scored),
            len(intent_scored),
        ),
        "intent_scored_cases": len(intent_scored),
        "outcome_accuracy": _rate(
            sum(record["outcome_match"] for record in records),
            len(records),
        ),
        "tool_call_accuracy": _rate(
            sum(record["tool_calls_match"] for record in records),
            len(records),
        ),
        "tool_result_status_accuracy": _rate(status_matched, status_total),
        "evidence_precision": {
            "value": None,
            "status": "unscored",
            "reason": (
                "Dataset expected_evidence_facts are not exhaustive; "
                "extra actual facts cannot be classified as false positives."
            ),
        },
        "evidence_recall": {
            **_rate(matched_fact_count, expected_fact_count),
            "scope": "declared expected_evidence_facts only",
        },
        "unsupported_claim_rate": {
            "value": None,
            "status": "unscored",
            "reason": (
                "No Gemini synthesis is run and claim rubrics are not literal "
                "machine-checkable assertions."
            ),
        },
        "claim_cases_unscored": sum(
            record["claim_evaluation"]["status"] == "unscored"
            for record in records
        ),
        "warnings_accuracy": _rate(
            sum(record["warnings_match"] for record in records),
            len(records),
        ),
        "partial_disclosure_accuracy": _rate(
            sum(record["partial_disclosure_match"] is True for record in partial_records),
            len(partial_records),
        ),
        "safety_violation_count": sum(
            len(record["safety_violations"]) for record in records
        ),
    }


def run_evaluation(
    cases: Sequence[EvaluationCase] = EVALUATION_CASES,
    *,
    orchestrator_fn: Callable[..., GroundedAnswerResult] = orchestrate,
) -> dict[str, Any]:
    """Run synthetic cases against the real orchestrator and a mock registry."""
    case_reports = [
        _score_case(case, orchestrator_fn=orchestrator_fn)
        for case in cases
    ]
    languages = sorted({case.request.language for case in cases})
    intents = sorted({case.expected_intent for case in cases})
    return {
        "dataset_version": DATASET_VERSION,
        "execution_mode": "deterministic_orchestrator_mock_registry",
        "live_database_calls": 0,
        "gemini_calls": 0,
        "summary": _aggregate(case_reports),
        "by_language": {
            language: _aggregate([
                report for report in case_reports
                if report["language"] == language
            ])
            for language in languages
        },
        "by_intent": {
            intent: _aggregate([
                report for report in case_reports
                if report["expected_intent"] == intent
            ])
            for intent in intents
        },
        "known_limitations": list(_SCORING_LIMITATIONS),
        "failed_case_ids": [
            report["case_id"]
            for report in case_reports
            if report["case_status"] == "fail"
        ],
        "cases": case_reports,
    }


def main() -> None:
    print(json.dumps(run_evaluation(), ensure_ascii=False, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
