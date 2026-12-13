import unittest
from datetime import datetime, timezone
from uuid import uuid4

from pydantic import ValidationError

from app.agents.contracts import (
    EvidenceFact,
    GroundedAnswerResult,
    OrchestrationTask,
    OrchestratorRequest,
    PredictionMetadata,
    ToolId,
    ToolResult,
)


class AgentContractTests(unittest.TestCase):
    def setUp(self):
        self.request_id = uuid4()
        self.now = datetime.now(timezone.utc)

    def create_task(self, **overrides):
        values = {
            "request_id": self.request_id,
            "intent": "sla_query",
            "question": "Show today's SLA status.",
            "language": "en",
            "tool_ids": [ToolId.SLA_ORDERS],
            "read_only": True,
            "deadline_at": self.now,
        }
        values.update(overrides)
        return OrchestrationTask(**values)

    def create_evidence(self, **overrides):
        values = {
            "source_tool": ToolId.RAG_DELIVERY_RECORDS,
            "record_type": "delivery",
            "record_id": "delivery-123",
            "field": "delivery_status",
            "value": "DELIVERED",
            "kind": "observed",
            "source_service": "retrieval_service",
            "retrieved_at": self.now,
        }
        values.update(overrides)
        return EvidenceFact(**values)

    def create_prediction(self, **overrides):
        values = {
            "model_identifier": "synthetic_sla_risk_v1",
            "model_version": "1",
            "prediction_point": "pack_completion",
            "threshold": 0.65,
            "is_experimental": True,
            "notice": "Experimental prediction; not a calibrated estimate.",
        }
        values.update(overrides)
        return PredictionMetadata(**values)

    def test_valid_models_construct(self):
        request = OrchestratorRequest(
            request_id=self.request_id,
            question="  Hello  ",
            language="te",
            order_number="SYN-ORD-1",
        )
        task = self.create_task()
        evidence = self.create_evidence()
        tool_result = ToolResult(
            tool_id=ToolId.SLA_ORDERS,
            status="ok",
            evidence=[evidence],
        )
        answer = GroundedAnswerResult(
            request_id=self.request_id,
            status="ok",
            answer="SLA status is based on the retrieved record.",
            evidence=[evidence],
            evidence_coverage="complete",
        )

        self.assertEqual(request.question, "Hello")
        self.assertEqual(task.tool_ids, (ToolId.SLA_ORDERS,))
        self.assertEqual(tool_result.evidence[0].record_id, "delivery-123")
        self.assertEqual(answer.request_id, self.request_id)

    def test_tool_result_unavailable_cannot_contain_data(self):
        unavailable = ToolResult(
            tool_id=ToolId.OPERATIONS_OVERVIEW,
            status="unavailable",
            error_code="tool_execution_failed",
        )
        self.assertIsNone(unavailable.data)

        with self.assertRaises(ValidationError):
            ToolResult(
                tool_id=ToolId.OPERATIONS_OVERVIEW,
                status="unavailable",
                data={"orders": []},
                error_code="tool_execution_failed",
            )

    def test_tool_result_preserves_non_unavailable_statuses(self):
        for status, data in (
            ("ok", {"records": []}),
            ("partial", {"partners": None, "performance": []}),
            ("not_found", []),
        ):
            with self.subTest(status=status):
                result = ToolResult(
                    tool_id=ToolId.RAG_DELIVERY_RECORDS,
                    status=status,
                    data=data,
                )
                self.assertEqual(result.status, status)
                self.assertEqual(result.data, data)

    def test_invalid_language_is_rejected(self):
        for model, values in (
            (
                OrchestratorRequest,
                {
                    "request_id": self.request_id,
                    "question": "Question",
                    "language": "fr",
                },
            ),
            (
                OrchestrationTask,
                {
                    "request_id": self.request_id,
                    "intent": "sla_query",
                    "question": "Question",
                    "language": "fr",
                    "tool_ids": [ToolId.SLA_ORDERS],
                    "read_only": True,
                    "deadline_at": self.now,
                },
            ),
        ):
            with self.subTest(model=model.__name__), self.assertRaises(
                ValidationError
            ):
                model(**values)

    def test_malformed_uuids_are_rejected(self):
        with self.assertRaises(ValidationError):
            OrchestratorRequest(
                request_id="not-a-uuid",
                question="Question",
                language="en",
            )

        with self.assertRaises(ValidationError):
            self.create_task(request_id="not-a-uuid")

    def test_unknown_tool_id_is_rejected(self):
        with self.assertRaises(ValidationError):
            self.create_task(tool_ids=["orders.write"])

    def test_unknown_fields_are_rejected_across_all_contract_models(self):
        evidence = self.create_evidence()
        models = (
            OrchestratorRequest(
                request_id=self.request_id,
                question="Question",
                language="en",
            ),
            self.create_task(),
            evidence,
            ToolResult(tool_id=ToolId.SLA_ORDERS, status="ok"),
            GroundedAnswerResult(
                request_id=self.request_id,
                status="ok",
                answer="Answer",
                evidence_coverage="complete",
            ),
        )

        for model in models:
            with self.subTest(model=type(model).__name__), self.assertRaises(
                ValidationError
            ):
                type(model).model_validate(
                    {**model.model_dump(), "unexpected": "value"}
                )

    def test_read_only_false_is_rejected(self):
        with self.assertRaises(ValidationError):
            self.create_task(read_only=False)

    def test_invalid_evidence_kind_is_rejected(self):
        with self.assertRaises(ValidationError):
            self.create_evidence(kind="estimated")

    def test_required_fields_are_enforced(self):
        with self.assertRaises(ValidationError):
            OrchestratorRequest(question="Question", language="en")

        with self.assertRaises(ValidationError):
            self.create_evidence(field=None)

    def test_duplicate_tool_ids_are_rejected(self):
        with self.assertRaises(ValidationError):
            self.create_task(
                tool_ids=[ToolId.SLA_ORDERS, ToolId.SLA_ORDERS]
            )

    def test_task_rejects_incompatible_intent_and_tool_combinations(self):
        with self.assertRaises(ValidationError):
            self.create_task(
                intent="operations_overview",
                tool_ids=[ToolId.SLA_ORDERS],
            )

        with self.assertRaises(ValidationError):
            self.create_task(
                intent="greeting",
                tool_ids=[ToolId.SLA_ORDERS],
            )

        self.assertEqual(
            self.create_task(
                intent="greeting",
                tool_ids=[],
            ).tool_ids,
            (),
        )

    def test_exception_task_requires_scoped_preflight_and_retrieval(self):
        task = self.create_task(
            intent="exception_query",
            tool_ids=[
                ToolId.RAG_DELIVERY_RECORDS,
                ToolId.EXCEPTIONS_FOR_SCOPE,
            ],
            order_number="SYN-ORD-1",
        )
        self.assertEqual(
            task.tool_ids,
            (
                ToolId.RAG_DELIVERY_RECORDS,
                ToolId.EXCEPTIONS_FOR_SCOPE,
            ),
        )

        with self.assertRaises(ValidationError):
            self.create_task(
                intent="exception_query",
                tool_ids=[ToolId.EXCEPTIONS_FOR_SCOPE],
                order_number="SYN-ORD-1",
            )

        with self.assertRaises(ValidationError):
            self.create_task(
                intent="exception_query",
                tool_ids=[
                    ToolId.RAG_DELIVERY_RECORDS,
                    ToolId.EXCEPTIONS_FOR_SCOPE,
                ],
            )

    def test_grounded_answer_accepts_explicit_non_success_outcomes(self):
        for status in ("needs_clarification", "unsupported"):
            with self.subTest(status=status):
                result = GroundedAnswerResult(
                    request_id=self.request_id,
                    status=status,
                    answer="Please clarify your request.",
                    evidence_coverage="insufficient",
                )
                self.assertEqual(result.status, status)

    def test_deadline_must_be_timezone_aware(self):
        with self.assertRaises(ValidationError):
            self.create_task(deadline_at=datetime(2026, 12, 12, 10, 0, 0))

        task = self.create_task(deadline_at=self.now)
        self.assertEqual(task.deadline_at, self.now)

    def test_order_number_is_trimmed_without_changing_its_value(self):
        request = OrchestratorRequest(
            request_id=self.request_id,
            question="Question",
            language="en",
            order_number="  SYN-ORD-1  ",
        )
        task = self.create_task(order_number="  SYN-ORD-1  ")

        self.assertEqual(request.order_number, "SYN-ORD-1")
        self.assertEqual(task.order_number, "SYN-ORD-1")

        with self.assertRaises(ValidationError):
            OrchestratorRequest(
                request_id=self.request_id,
                question="Question",
                language="en",
                order_number="   ",
            )

    def test_computed_evidence_requires_a_non_empty_derivation(self):
        computed = self.create_evidence(
            kind="computed",
            derivation="SLA status calculated from stored timestamps.",
        )
        self.assertEqual(
            computed.derivation,
            "SLA status calculated from stored timestamps.",
        )

        for derivation in (None, "", "   "):
            with self.subTest(derivation=derivation), self.assertRaises(
                ValidationError
            ):
                self.create_evidence(kind="computed", derivation=derivation)

    def test_predicted_evidence_requires_structured_metadata(self):
        predicted = self.create_evidence(
            kind="predicted",
            prediction=self.create_prediction(),
        )
        self.assertTrue(predicted.prediction.is_experimental)

        with self.assertRaises(ValidationError):
            self.create_evidence(kind="predicted")

        with self.assertRaises(ValidationError):
            self.create_evidence(
                kind="predicted",
                prediction=self.create_prediction(model_version=" "),
            )

    def test_observed_evidence_rejects_prediction_metadata(self):
        with self.assertRaises(ValidationError):
            self.create_evidence(prediction=self.create_prediction())

    def test_evidence_value_is_json_compatible_and_serializable(self):
        evidence = self.create_evidence(
            value={"status": "DELIVERED", "measurements": [1, 2.5, None]}
        )

        self.assertEqual(
            evidence.model_dump(mode="json")["value"],
            {"status": "DELIVERED", "measurements": [1, 2.5, None]},
        )

        with self.assertRaises(ValidationError):
            self.create_evidence(value=float("nan"))

        with self.assertRaises(ValidationError):
            self.create_evidence(value=object())

    def test_tuple_tool_ids_serialize_as_json_values(self):
        task = self.create_task(
            intent="multi_domain",
            tool_ids=[ToolId.SLA_ORDERS, ToolId.DELIVERY_OVERVIEW],
        )

        self.assertEqual(
            task.model_dump(mode="json")["tool_ids"],
            ["sla.orders", "delivery.overview"],
        )

    def test_task_is_immutable(self):
        task = self.create_task()

        with self.assertRaises(ValidationError):
            task.intent = "general"

        with self.assertRaises(AttributeError):
            task.tool_ids.append(ToolId.DELIVERY_OVERVIEW)


if __name__ == "__main__":
    unittest.main()
