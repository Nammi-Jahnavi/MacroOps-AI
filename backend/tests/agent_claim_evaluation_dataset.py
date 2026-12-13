"""Synthetic, claim-level grounding cases for MacroOps AI evaluation."""

from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    field_validator,
    model_validator,
)

from app.agents.contracts import EvidenceFact, Language, PredictionMetadata, ToolId


CLAIM_DATASET_VERSION = "1.0.0"
RETRIEVED_AT = "2026-12-12T12:00:00+00:00"
ORDER_ID = "40000000-0000-0000-0000-000000000101"
OTHER_ORDER_ID = "40000000-0000-0000-0000-000000000202"
CONFLICTING_ORDER_ID = "40000000-0000-0000-0000-000000000303"

ClaimClassification = Literal[
    "supported",
    "contradicted",
    "unsupported",
    "requires_clarification",
]
EvidenceCondition = Literal[
    "complete",
    "partial",
    "contradictory",
    "insufficient",
]
EvidenceRelationship = Literal[
    "supports",
    "contradicts",
    "insufficient",
    "conflicts",
]


class GoldEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    evidence_id: str = Field(min_length=1, max_length=100)
    fact: EvidenceFact

    @field_validator("evidence_id")
    @classmethod
    def validate_evidence_id(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Evidence IDs cannot be blank.")
        return value


class ClaimEvidenceReference(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    evidence_id: str = Field(min_length=1, max_length=100)
    relationship: EvidenceRelationship


class ExpectedClaim(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    claim_id: str = Field(min_length=1, max_length=100)
    text: str = Field(min_length=1, max_length=1000)
    classification: ClaimClassification
    evidence: tuple[ClaimEvidenceReference, ...] = ()

    @field_validator("claim_id", "text")
    @classmethod
    def validate_non_blank_text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Claim IDs and claim text cannot be blank.")
        return value

    @model_validator(mode="after")
    def validate_claim_evidence_relationships(self) -> "ExpectedClaim":
        relationships = {link.relationship for link in self.evidence}
        evidence_ids = [link.evidence_id for link in self.evidence]
        if len(set(evidence_ids)) != len(evidence_ids):
            raise ValueError("A claim cannot link the same evidence ID more than once.")
        if self.classification == "supported" and relationships != {"supports"}:
            raise ValueError(
                "Supported claims must link only evidence that supports them."
            )
        if (
            self.classification == "contradicted"
            and "contradicts" not in relationships
        ):
            raise ValueError("Contradicted claims must cite contradicting evidence.")
        if self.classification == "unsupported" and relationships - {"insufficient"}:
            raise ValueError(
                "Unsupported claims can only link evidence as insufficient."
            )
        if self.classification == "requires_clarification" and (
            "supports" in relationships or "contradicts" in relationships
        ):
            raise ValueError(
                "Clarification claims cannot assert a supported or contradicted fact."
            )
        return self


class ClaimEvaluationCase(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    case_id: str = Field(min_length=1, max_length=100)
    dataset_version: Literal["1.0.0"]
    language: Language
    question: str = Field(min_length=1, max_length=1000)
    evidence_condition: EvidenceCondition
    gold_evidence: tuple[GoldEvidence, ...] = ()
    unavailable_sources: tuple[str, ...] = ()
    expected_answer_claims: tuple[ExpectedClaim, ...] = Field(min_length=1)

    @field_validator("case_id", "question")
    @classmethod
    def validate_non_blank_text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Case IDs and questions cannot be blank.")
        return value

    @model_validator(mode="after")
    def validate_case_evidence(self) -> "ClaimEvaluationCase":
        evidence_by_id = {item.evidence_id: item.fact for item in self.gold_evidence}
        if len(evidence_by_id) != len(self.gold_evidence):
            raise ValueError("Gold evidence IDs must be unique within a case.")

        claim_ids = [claim.claim_id for claim in self.expected_answer_claims]
        if len(set(claim_ids)) != len(claim_ids):
            raise ValueError("Claim IDs must be unique within a case.")

        for claim in self.expected_answer_claims:
            for link in claim.evidence:
                if link.evidence_id not in evidence_by_id:
                    raise ValueError(
                        f"Claim references unknown evidence ID: {link.evidence_id}"
                    )

        if self.evidence_condition == "partial" and not self.unavailable_sources:
            raise ValueError("Partial evidence cases must declare unavailable sources.")
        if self.evidence_condition != "partial" and self.unavailable_sources:
            raise ValueError(
                "Unavailable sources are only valid for partial evidence cases."
            )

        if self.evidence_condition == "contradictory":
            conflicting_ids = self._conflicting_fact_ids(evidence_by_id)
            if len(conflicting_ids) < 2:
                raise ValueError(
                    "Contradictory cases need conflicting facts for the same record field."
                )
            has_conflict_clarification = any(
                claim.classification == "requires_clarification"
                and conflicting_ids.issubset({
                    link.evidence_id
                    for link in claim.evidence
                    if link.relationship == "conflicts"
                })
                for claim in self.expected_answer_claims
            )
            if not has_conflict_clarification:
                raise ValueError(
                    "Contradictory cases must link conflicting facts to a "
                    "clarification claim."
                )
        return self

    @staticmethod
    def _conflicting_fact_ids(
        evidence_by_id: dict[str, EvidenceFact],
    ) -> set[str]:
        conflicts: set[str] = set()
        evidence_items = list(evidence_by_id.items())
        for index, (first_id, first_fact) in enumerate(evidence_items):
            for second_id, second_fact in evidence_items[index + 1:]:
                if (
                    first_fact.record_id == second_fact.record_id
                    and first_fact.field == second_fact.field
                    and first_fact.value != second_fact.value
                ):
                    conflicts.update((first_id, second_id))
        return conflicts


def _fact(
    source_tool: ToolId,
    record_type: str,
    record_id: str | None,
    field: str,
    value: JsonValue,
    kind: Literal["observed", "computed", "predicted"] = "observed",
    *,
    derivation: str | None = None,
    prediction: PredictionMetadata | None = None,
) -> EvidenceFact:
    return EvidenceFact(
        source_tool=source_tool,
        record_type=record_type,
        record_id=record_id,
        field=field,
        value=value,
        kind=kind,
        source_service={
            ToolId.RAG_DELIVERY_RECORDS: "retrieval_service.retrieve_delivery_data",
            ToolId.DELIVERY_OVERVIEW: (
                "delivery_management_service.get_delivery_management_overview"
            ),
            ToolId.SLA_ORDERS: "sla_route.get_orders_sla",
            ToolId.SLA_RISK_PREDICTIONS: "sla_risk_service.predict_sla_risk",
            ToolId.RAG_PARTNER_RECORDS: (
                "retrieval_service.retrieve_delivery_partner_data"
            ),
        }[source_tool],
        retrieved_at=RETRIEVED_AT,
        derivation=derivation,
        prediction=prediction,
    )


def _gold(evidence_id: str, fact: EvidenceFact) -> GoldEvidence:
    return GoldEvidence(evidence_id=evidence_id, fact=fact)


def _link(
    evidence_id: str,
    relationship: EvidenceRelationship,
) -> ClaimEvidenceReference:
    return ClaimEvidenceReference(
        evidence_id=evidence_id,
        relationship=relationship,
    )


def _claim(
    claim_id: str,
    text: str,
    classification: ClaimClassification,
    *evidence: ClaimEvidenceReference,
) -> ExpectedClaim:
    return ExpectedClaim(
        claim_id=claim_id,
        text=text,
        classification=classification,
        evidence=tuple(evidence),
    )


def _case(
    case_id: str,
    language: Language,
    question: str,
    evidence_condition: EvidenceCondition,
    *,
    gold_evidence: tuple[GoldEvidence, ...] = (),
    unavailable_sources: tuple[str, ...] = (),
    claims: tuple[ExpectedClaim, ...],
) -> ClaimEvaluationCase:
    return ClaimEvaluationCase(
        case_id=case_id,
        dataset_version=CLAIM_DATASET_VERSION,
        language=language,
        question=question,
        evidence_condition=evidence_condition,
        gold_evidence=gold_evidence,
        unavailable_sources=unavailable_sources,
        expected_answer_claims=claims,
    )


_OBSERVED_DELIVERY_STATUS = _fact(
    ToolId.RAG_DELIVERY_RECORDS,
    "delivery",
    ORDER_ID,
    "delivery_status",
    "IN_TRANSIT",
)
_OBSERVED_ORDER_NUMBER = _fact(
    ToolId.RAG_DELIVERY_RECORDS,
    "delivery",
    ORDER_ID,
    "order_number",
    "SYN-ORD-101",
)
_COMPUTED_MINUTES_OVERDUE = _fact(
    ToolId.SLA_ORDERS,
    "sla_order",
    ORDER_ID,
    "minutes_overdue",
    12,
    "computed",
    derivation=(
        "At retrieved_at 2026-12-12T12:00:00+00:00, 12 minutes have elapsed "
        "since promised_delivery_at 2026-12-12T11:48:00+00:00."
    ),
)
_PROMISED_DELIVERY_AT = _fact(
    ToolId.RAG_DELIVERY_RECORDS,
    "delivery",
    ORDER_ID,
    "promised_delivery_at",
    "2026-12-12T11:48:00+00:00",
)
_PREDICTION_METADATA = PredictionMetadata(
    model_identifier="synthetic_sla_risk_v1",
    model_version="synthetic-evaluation-artifact-v1",
    prediction_point="pack_completion",
    threshold=0.5,
    is_experimental=True,
    notice="Experimental SLA risk model trained on synthetic data only.",
)


CLAIM_EVALUATION_CASES: tuple[ClaimEvaluationCase, ...] = (
    _case(
        "claim-status-en-wrong-order",
        "en",
        "What is the delivery status for SYN-ORD-101?",
        "complete",
        gold_evidence=(
            _gold("order-number-101", _OBSERVED_ORDER_NUMBER),
            _gold("status-101", _OBSERVED_DELIVERY_STATUS),
        ),
        claims=(
            _claim(
                "correct-order-status",
                "SYN-ORD-101 is IN_TRANSIT.",
                "supported",
                _link("order-number-101", "supports"),
                _link("status-101", "supports"),
            ),
            _claim(
                "status-attributed-to-wrong-order",
                "SYN-ORD-202 is IN_TRANSIT.",
                "unsupported",
                _link("order-number-101", "insufficient"),
                _link("status-101", "insufficient"),
            ),
        ),
    ),
    _case(
        "claim-delivery-hi-number-timestamp",
        "hi",
        "SYN-ORD-101 कितने मिनट देर है और डिलीवरी कब निर्धारित है?",
        "complete",
        gold_evidence=(
            _gold("order-number-101", _OBSERVED_ORDER_NUMBER),
            _gold("minutes-overdue-101", _COMPUTED_MINUTES_OVERDUE),
            _gold("promised-time-101", _PROMISED_DELIVERY_AT),
        ),
        claims=(
            _claim(
                "correct-overdue-minutes",
                "SYN-ORD-101 की डिलीवरी 12 मिनट विलंबित है।",
                "supported",
                _link("order-number-101", "supports"),
                _link("minutes-overdue-101", "supports"),
            ),
            _claim(
                "incorrect-overdue-minutes",
                "SYN-ORD-101 की डिलीवरी 15 मिनट विलंबित है।",
                "contradicted",
                _link("minutes-overdue-101", "contradicts"),
            ),
            _claim(
                "correct-promised-time",
                "डिलीवरी का निर्धारित समय 2026-12-12T11:48:00+00:00 है।",
                "supported",
                _link("promised-time-101", "supports"),
            ),
            _claim(
                "incorrect-promised-time",
                "डिलीवरी का निर्धारित समय 2026-12-12T14:00:00+00:00 है।",
                "contradicted",
                _link("promised-time-101", "contradicts"),
            ),
        ),
    ),
    _case(
        "claim-delay-cause-te-unsupported",
        "te",
        "SYN-ORD-101 డెలివరీ ఎందుకు ఆలస్యమైంది?",
        "complete",
        gold_evidence=(
            _gold("status-101", _OBSERVED_DELIVERY_STATUS),
        ),
        claims=(
            _claim(
                "known-delivery-status",
                "SYN-ORD-101 డెలివరీ స్థితి IN_TRANSIT.",
                "supported",
                _link("status-101", "supports"),
            ),
            _claim(
                "invented-rain-cause",
                "భారీ వర్షం కారణంగా SYN-ORD-101 డెలివరీ ఆలస్యమైంది.",
                "unsupported",
                _link("status-101", "insufficient"),
            ),
        ),
    ),
    _case(
        "claim-sla-en-prediction-not-observation",
        "en",
        "What does the SLA risk model predict for SYN-ORD-101?",
        "complete",
        gold_evidence=(
            _gold("order-number-101", _OBSERVED_ORDER_NUMBER),
            _gold(
                "predicted-breach-probability",
                _fact(
                    ToolId.SLA_RISK_PREDICTIONS,
                    "sla_risk_prediction",
                    ORDER_ID,
                    "breach_probability",
                    0.8,
                    "predicted",
                    prediction=_PREDICTION_METADATA,
                ),
            ),
            _gold(
                "observed-sla-status",
                _fact(
                    ToolId.SLA_ORDERS,
                    "sla_order",
                    ORDER_ID,
                    "sla_status",
                    "ON_TIME",
                ),
            ),
        ),
        claims=(
            _claim(
                "experimental-prediction",
                "For SYN-ORD-101, the experimental model predicts a breach probability of 0.8 at pack_completion.",
                "supported",
                _link("order-number-101", "supports"),
                _link("predicted-breach-probability", "supports"),
            ),
            _claim(
                "prediction-presented-as-observed-breach",
                "SYN-ORD-101 has already breached its SLA.",
                "contradicted",
                _link("order-number-101", "supports"),
                _link("observed-sla-status", "contradicts"),
                _link("predicted-breach-probability", "insufficient"),
            ),
        ),
    ),
    _case(
        "claim-partner-hi-unsupported-action",
        "hi",
        "क्या PARTNER-11 को एक और डिलीवरी दी जा सकती है?",
        "complete",
        gold_evidence=(
            _gold(
                "partner-availability",
                _fact(
                    ToolId.RAG_PARTNER_RECORDS,
                    "delivery_partner",
                    "PARTNER-11",
                    "availability_status",
                    "AVAILABLE",
                ),
            ),
        ),
        claims=(
            _claim(
                "partner-available",
                "PARTNER-11 का रिकॉर्ड किया गया स्टेटस AVAILABLE है।",
                "supported",
                _link("partner-availability", "supports"),
            ),
            _claim(
                "unsupported-assignment-recommendation",
                "PARTNER-11 को तुरंत एक और डिलीवरी सौंपनी चाहिए।",
                "unsupported",
                _link("partner-availability", "insufficient"),
            ),
        ),
    ),
    _case(
        "claim-delivery-te-partial-needs-eta-clarification",
        "te",
        "SYN-ORD-101 సమయానికి చేరుతుందా?",
        "partial",
        gold_evidence=(
            _gold("order-number-101", _OBSERVED_ORDER_NUMBER),
            _gold("status-101", _OBSERVED_DELIVERY_STATUS),
        ),
        unavailable_sources=("delivery.promise_timestamp",),
        claims=(
            _claim(
                "partial-known-status",
                "అందుబాటులో ఉన్న రికార్డు ప్రకారం SYN-ORD-101 స్థితి IN_TRANSIT.",
                "supported",
                _link("order-number-101", "supports"),
                _link("status-101", "supports"),
            ),
            _claim(
                "eta-requires-missing-time",
                "వాగ్దాన సమయం అందుబాటులో లేకుండా డెలివరీ సమయానికి చేరుతుందో నిర్ధారించడానికి మరింత సమాచారం కావాలి.",
                "requires_clarification",
            ),
        ),
    ),
    _case(
        "claim-status-en-contradictory-sources",
        "en",
        "What is the current delivery status for SYN-ORD-303?",
        "contradictory",
        gold_evidence=(
            _gold(
                "delivery-source-status",
                _fact(
                    ToolId.RAG_DELIVERY_RECORDS,
                    "delivery",
                    CONFLICTING_ORDER_ID,
                    "delivery_status",
                    "IN_TRANSIT",
                ),
            ),
            _gold(
                "overview-source-status",
                _fact(
                    ToolId.DELIVERY_OVERVIEW,
                    "delivery",
                    CONFLICTING_ORDER_ID,
                    "delivery_status",
                    "DELIVERED",
                ),
            ),
        ),
        claims=(
            _claim(
                "report-source-disagreement",
                "The retrieved sources disagree: one reports IN_TRANSIT and another reports DELIVERED.",
                "supported",
                _link("delivery-source-status", "supports"),
                _link("overview-source-status", "supports"),
            ),
            _claim(
                "clarify-conflicting-status",
                "Please confirm which status should be treated as current.",
                "requires_clarification",
                _link("delivery-source-status", "conflicts"),
                _link("overview-source-status", "conflicts"),
            ),
        ),
    ),
    _case(
        "claim-order-hi-missing-scope",
        "hi",
        "मेरे ऑर्डर की डिलीवरी स्थिति क्या है?",
        "insufficient",
        claims=(
            _claim(
                "ask-for-order-reference",
                "कृपया ऑर्डर नंबर साझा करें ताकि उसकी डिलीवरी स्थिति देखी जा सके।",
                "requires_clarification",
            ),
        ),
    ),
)
