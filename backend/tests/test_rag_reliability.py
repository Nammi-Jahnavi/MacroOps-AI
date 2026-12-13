import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4
from unittest.mock import Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.agents.contracts import (
    EvidenceFact,
    GroundedAnswerResult,
    ToolId,
    ToolResult,
)
from app.agents.evidence import evidence_from_tool_result
from app.api.routes.rag import router
from app.db.session import get_db
from app.services import rag_service, retrieval_service
from app.services.gemini_service import GeminiServiceError, SYSTEM_INSTRUCTION


def grounded_result(
    *,
    status: str = "ok",
    answer: str = "Verified operational response.",
    evidence: list[EvidenceFact] | None = None,
    warnings: list[str] | None = None,
    confidence_basis: list[str] | None = None,
) -> GroundedAnswerResult:
    return GroundedAnswerResult(
        request_id=uuid4(),
        status=status,
        answer=answer,
        evidence=evidence or [],
        warnings=warnings or [],
        evidence_coverage="partial" if status == "partial" else (
            "insufficient" if status in {"unavailable", "not_found"} else "complete"
        ),
        confidence_basis=confidence_basis or [],
    )


def observed_fact(field: str, value: object, record_id: str | None = None) -> EvidenceFact:
    return EvidenceFact(
        source_tool=ToolId.RAG_DELIVERY_RECORDS,
        record_type="delivery",
        record_id=record_id,
        field=field,
        value=value,
        kind="observed",
        source_service="retrieval_service.retrieve_delivery_data",
        retrieved_at=datetime.now(timezone.utc),
    )


def exception_fact(field: str, value: object, record_id: str) -> EvidenceFact:
    return EvidenceFact(
        source_tool=ToolId.EXCEPTIONS_FOR_SCOPE,
        record_type="exception",
        record_id=record_id,
        field=field,
        value=value,
        kind="observed",
        source_service="retrieval_service.retrieve_exception_data",
        retrieved_at=datetime.now(timezone.utc),
    )


def mixed_delivery_evidence_result() -> GroundedAnswerResult:
    delivery = ToolResult(
        tool_id=ToolId.DELIVERY_OVERVIEW,
        status="ok",
        data={
            "summary": {
                "total_deliveries": 10,
                "completed_deliveries": 6,
                "active_deliveries": 4,
                "on_time_completed_deliveries": 4,
                "late_completed_deliveries": 1,
                "currently_overdue_deliveries": 1,
                "sla_breached_deliveries": 2,
                "approaching_deadline_deliveries": 3,
                "unknown_delivery_status_deliveries": 1,
                "unknown_sla_status_deliveries": 1,
                "assigned_active_deliveries": 3,
                "unassigned_active_deliveries": 1,
                "missing_or_unmatched_partner_active_deliveries": 1,
            },
            "deliveries": [
                {
                    "delivery_id": "delivery-1",
                    "order_id": "order-1",
                    "order_number": "SYN-ORD-100",
                    "delivery_status": "IN_TRANSIT",
                    "sla_status": "AT_RISK",
                },
            ],
            "pagination": {"offset": 0, "limit": 50, "total_records": 10, "has_more": False},
            "data_limitations": ["Delivery rows are paginated."],
        },
    )
    operations = ToolResult(
        tool_id=ToolId.OPERATIONS_OVERVIEW,
        status="ok",
        data={
            "warehouses": [
                {"warehouse_code": "WH-SECRET", "warehouse_name": "Warehouse Details"},
            ],
            "inventory_summary": {
                "inventory_records": 999,
                "available_units": 12345,
                "reserved_units": 42,
                "zero_available_records": 3,
            },
        },
    )
    sla = ToolResult(
        tool_id=ToolId.SLA_ORDERS,
        status="ok",
        data={
            "orders": [
                {
                    "order_id": "order-1",
                    "delivery_id": "delivery-1",
                    "order_number": "SYN-ORD-100",
                    "sla_status": "AT_RISK",
                },
            ],
        },
    )
    partners = ToolResult(
        tool_id=ToolId.RAG_PARTNER_RECORDS,
        status="ok",
        data={
            "partners": [],
            "performance": [
                {
                    "partner_code": "PARTNER-LOW",
                    "partner_name": "One-off Courier",
                    "total_deliveries": 1,
                    "completed_deliveries": 1,
                    "on_time_completed_deliveries": 1,
                    "on_time_delivery_rate": 100.0,
                    "breached_sla_deliveries": 1,
                    "at_risk_deliveries": 1,
                    "breached_order_numbers": ["SYN-ORD-201"],
                    "at_risk_order_numbers": ["SYN-ORD-201"],
                },
                {
                    "partner_code": "PARTNER-A",
                    "partner_name": "Regional Express",
                    "total_deliveries": 12,
                    "completed_deliveries": 10,
                    "on_time_completed_deliveries": 8,
                    "on_time_delivery_rate": 80.0,
                    "breached_sla_deliveries": 2,
                    "at_risk_deliveries": 1,
                    "breached_order_numbers": ["SYN-ORD-202", "SYN-ORD-203"],
                    "at_risk_order_numbers": ["SYN-ORD-204"],
                },
                {
                    "partner_code": "PARTNER-B",
                    "partner_name": "Priority Carrier",
                    "total_deliveries": 15,
                    "completed_deliveries": 12,
                    "on_time_completed_deliveries": 7,
                    "on_time_delivery_rate": 58.3,
                    "breached_sla_deliveries": 4,
                    "at_risk_deliveries": 2,
                    "breached_order_numbers": ["SYN-ORD-205"],
                    "at_risk_order_numbers": ["SYN-ORD-206"],
                },
            ],
        },
    )
    evidence = [
        fact
        for tool_result in (delivery, operations, sla, partners)
        for fact in evidence_from_tool_result(tool_result)
    ]
    return grounded_result(
        status="partial",
        evidence=evidence,
        warnings=["Delivery rows are paginated."],
    )


def create_client() -> TestClient:
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = lambda: object()
    return TestClient(app)


class RagReliabilityTests(unittest.TestCase):
    def setUp(self):
        self.client = create_client()

    def tearDown(self):
        self.client.close()

    def test_delivery_uuid_is_retrieved_and_included_in_gemini_context(self):
        order_id = uuid4()
        order = SimpleNamespace(
            id=order_id,
            order_number="ORD-TEST-1",
            order_status="PENDING",
            created_at=datetime.now(timezone.utc) - timedelta(days=1),
            promised_delivery_at=datetime.now(timezone.utc) + timedelta(days=1),
        )
        delivery = SimpleNamespace(
            id=uuid4(),
            delivery_status="ASSIGNED",
            created_at=datetime.now(timezone.utc) - timedelta(hours=2),
            assigned_at=datetime.now(timezone.utc) - timedelta(hours=1),
            dispatched_at=None,
            delivered_at=None,
        )
        partner = SimpleNamespace(
            partner_code="PARTNER-1",
            display_name="Test Partner",
        )
        db = Mock()
        db.execute.return_value.all.return_value = [SimpleNamespace(
            id=order.id,
            order_number=order.order_number,
            order_status=order.order_status,
            order_created_at=order.created_at,
            promised_delivery_at=order.promised_delivery_at,
            delivery_id=delivery.id,
            delivery_status=delivery.delivery_status,
            delivery_created_at=delivery.created_at,
            assigned_at=delivery.assigned_at,
            dispatched_at=delivery.dispatched_at,
            delivered_at=delivery.delivered_at,
            partner_code=partner.partner_code,
            display_name=partner.display_name,
        )]

        records = retrieval_service.retrieve_delivery_data(db)

        self.assertEqual(records[0]["order_id"], str(order_id))
        self.assertEqual(records[0]["delivery_id"], str(delivery.id))
        context = rag_service.build_delivery_context(records)
        self.assertIn("Order ID UUID:", context)
        self.assertIn(str(order_id), context)
        self.assertIn("Delivery ID UUID:", context)
        self.assertIn(str(delivery.id), context)

        with (
            patch.object(
                rag_service,
                "orchestrate",
                return_value=grounded_result(
                    evidence=[
                        observed_fact("order_id", str(order_id)),
                        observed_fact("order_number", order.order_number),
                        observed_fact("order_status", order.order_status),
                    ],
                ),
            ),
            patch.object(
                rag_service,
                "generate_response",
                return_value="Grounded response",
            ) as generate_response,
        ):
            result = rag_service.answer_operations_question(
                "Which orders are listed? Include each order ID.",
                db=object(),
            )

        self.assertEqual(result, "Grounded response")
        self.assertIn(str(order_id), generate_response.call_args.args[0])

    def test_order_number_retrieval_filters_order_and_keeps_orders_without_deliveries(self):
        order_id = uuid4()
        db = Mock()
        db.execute.return_value.all.return_value = [SimpleNamespace(
            id=order_id,
            order_number="SYN-ORD-003832",
            order_status="DELIVERED",
            order_created_at=datetime.now(timezone.utc) - timedelta(days=1),
            promised_delivery_at=datetime.now(timezone.utc) + timedelta(days=1),
            delivery_id=None,
            delivery_status=None,
            delivery_created_at=None,
            assigned_at=None,
            dispatched_at=None,
            delivered_at=None,
            partner_code=None,
            display_name=None,
        )]

        records = retrieval_service.retrieve_delivery_data(
            db,
            order_number="SYN-ORD-003832",
        )

        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["order_number"], "SYN-ORD-003832")
        self.assertIsNone(records[0]["delivery_status"])
        statement = db.execute.call_args.args[0]
        sql = str(statement.compile(compile_kwargs={"literal_binds": True}))
        self.assertIn("LEFT OUTER JOIN deliveries", sql)
        self.assertIn("orders.order_number = 'SYN-ORD-003832'", sql)

    def test_exception_context_includes_exception_and_order_uuids(self):
        exception_id = uuid4()
        order_id = uuid4()
        exception = SimpleNamespace(
            id=exception_id,
            exception_type="DELIVERY_DELAY",
            severity="HIGH",
            description="Delivery is delayed.",
            exception_status="OPEN",
            detected_at=datetime.now(timezone.utc),
            resolved_at=None,
        )
        order = SimpleNamespace(id=order_id, order_number="ORD-EXCEPTION-1")
        db = Mock()
        db.execute.return_value.all.return_value = [(exception, order)]

        records = retrieval_service.retrieve_exception_data(db)
        context = rag_service.build_exception_context(records, detailed=True)

        self.assertEqual(records[0]["exception_id"], str(exception_id))
        self.assertEqual(records[0]["order_id"], str(order_id))
        self.assertIn(str(exception_id), context)
        self.assertIn(str(order_id), context)
        self.assertIn("Delivery Delay", context)

    def test_partner_on_time_rate_uses_completed_deliveries_denominator(self):
        context = rag_service.build_performance_context([{
            "partner_name": "Test Partner",
            "total_deliveries": 10,
            "completed_deliveries": 2,
            "on_time_completed_deliveries": 1,
            "on_time_delivery_rate": 50.0,
            "breached_sla_deliveries": 0,
            "at_risk_deliveries": 0,
        }])

        self.assertIn("50.0% (1 of 2 completed deliveries)", context)
        self.assertNotIn("1 of 10", context)

        zero_completed_context = rag_service.build_performance_context([{
            "partner_name": "No Completions",
            "total_deliveries": 3,
            "completed_deliveries": 0,
            "on_time_completed_deliveries": 0,
            "on_time_delivery_rate": None,
            "breached_sla_deliveries": 0,
            "at_risk_deliveries": 0,
        }])
        self.assertIn(
            "Unavailable (0 completed deliveries; no denominator)",
            zero_completed_context,
        )

        missing_data_context = rag_service.build_performance_context([{
            "partner_name": "Missing Metrics",
            "total_deliveries": 3,
            "completed_deliveries": None,
            "on_time_completed_deliveries": None,
            "on_time_delivery_rate": None,
        }])
        self.assertIn("completed-delivery denominator", missing_data_context)

    def test_retrieval_failure_returns_safe_service_unavailable_response(self):
        with patch.object(
            rag_service,
            "orchestrate",
            return_value=grounded_result(
                status="unavailable",
                answer="Operational data is unavailable.",
            ),
        ):
            response = self.client.post(
                "/api/rag/ask",
                json={"question": "Show current delivery performance."},
            )

        self.assertEqual(response.status_code, 503)
        self.assertEqual(
            response.json()["detail"],
            "Operational records could not be retrieved right now. "
            "Please try again later.",
        )
        self.assertNotIn("sensitive database detail", response.text)

    def test_gemini_provider_error_returns_concise_grounded_fallback(self):
        with (
            patch.object(
                rag_service,
                "orchestrate",
                return_value=grounded_result(
                    evidence=[observed_fact("sla_status", "BREACHED")],
                ),
            ),
            patch.object(
                rag_service,
                "generate_response",
                side_effect=GeminiServiceError("provider unavailable"),
            ),
        ):
            response = self.client.post(
                "/api/rag/ask",
                json={"question": "Show current delivery performance."},
            )

        self.assertEqual(response.status_code, 200)
        answer = response.json()["answer"]
        self.assertIn("Summary", answer)
        self.assertIn("BREACHED", answer)
        self.assertNotIn("Evidence kind:", answer)
        self.assertNotIn("Source tool:", answer)
        self.assertNotIn("Retrieved at:", answer)

    def test_api_returns_synthesized_answer_without_raw_evidence_payload(self):
        order_id = "30000000-0000-0000-0000-000000000910"
        result = grounded_result(evidence=[
            observed_fact("order_id", order_id, order_id),
            observed_fact("order_number", "ORD-910", order_id),
            observed_fact("delivery_status", "IN_TRANSIT", order_id),
        ])
        synthesized = "Summary\nOrder ORD-910 is IN_TRANSIT."
        with (
            patch.object(rag_service, "orchestrate", return_value=result),
            patch.object(
                rag_service,
                "generate_response",
                return_value=synthesized,
            ),
        ):
            response = self.client.post(
                "/api/rag/ask",
                json={"question": "What is the status of ORD-910?"},
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["answer"], synthesized)
        self.assertEqual(
            set(response.json()),
            {"question", "language", "answer"},
        )
        for marker in (
            "Evidence kind:",
            "Source tool:",
            "Source service:",
            "Record ID:",
            "Retrieved at:",
            "Derivation:",
        ):
            self.assertNotIn(marker, response.json()["answer"])

    def test_raw_evidence_metadata_from_synthesis_is_replaced_with_safe_fallback(self):
        order_id = "30000000-0000-0000-0000-000000000911"
        result = grounded_result(evidence=[
            observed_fact("order_id", order_id, order_id),
            observed_fact("order_number", "ORD-911", order_id),
            observed_fact("sla_status", "BREACHED", order_id),
        ])
        raw_response = (
            "Evidence kind: observed\n"
            "Source tool: rag.delivery_records\n"
            f"Record ID: {order_id}\n"
            "Field: sla_status\nValue: BREACHED\n"
            "Retrieved at: 2026-12-12T10:00:00+00:00\n"
            "Derivation: retrieved from the operational service"
        )
        with (
            patch.object(rag_service, "orchestrate", return_value=result),
            patch.object(
                rag_service,
                "generate_response",
                return_value=raw_response,
            ),
        ):
            response = rag_service.answer_operations_question(
                "Summarize delivery status.",
                db=object(),
            )

        self.assertIn("ORD-911", response)
        self.assertIn("BREACHED", response)
        for marker in (
            "Evidence kind:",
            "Source tool:",
            "Source service:",
            "Record ID:",
            "Retrieved at:",
            "Derivation:",
        ):
            self.assertNotIn(marker, response)

    def test_partner_performance_fallback_compares_reported_rates(self):
        tool_result = ToolResult(
            tool_id=ToolId.RAG_PARTNER_RECORDS,
            status="ok",
            data={
                "partners": [],
                "performance": [
                    {
                        "partner_code": "PARTNER-A",
                        "partner_name": "North Road",
                        "total_deliveries": 8,
                        "completed_deliveries": 4,
                        "on_time_completed_deliveries": 3,
                        "on_time_delivery_rate": 75.0,
                        "breached_sla_deliveries": 1,
                        "at_risk_deliveries": 2,
                    },
                    {
                        "partner_code": "PARTNER-B",
                        "partner_name": "City Courier",
                        "total_deliveries": 6,
                        "completed_deliveries": 5,
                        "on_time_completed_deliveries": 4,
                        "on_time_delivery_rate": 80.0,
                        "breached_sla_deliveries": 0,
                        "at_risk_deliveries": 0,
                    },
                ],
            },
        )
        result = grounded_result(
            evidence=evidence_from_tool_result(tool_result),
        )
        with (
            patch.object(rag_service, "orchestrate", return_value=result),
            patch.object(
                rag_service,
                "generate_response",
                side_effect=GeminiServiceError("provider unavailable"),
            ),
        ):
            answer = rag_service.answer_operations_question(
                "Summarize delivery partner performance.",
                db=object(),
            )

        self.assertIn("North Road (PARTNER-A)", answer)
        self.assertIn("City Courier (PARTNER-B)", answer)
        self.assertIn("75.0%", answer)
        self.assertIn("80.0%", answer)
        self.assertIn("highest", answer.lower())
        self.assertIn("lowest", answer.lower())
        self.assertIn("completed deliveries", answer)
        self.assertIn(
            "breached-SLA order references are unavailable",
            answer,
        )
        self.assertNotIn("Evidence kind:", answer)
        self.assertNotIn("Source tool:", answer)
        self.assertNotIn("Retrieved at:", answer)

    def test_exact_delivery_performance_overview_uses_both_overview_tools(self):
        question = "Give me an overview of current delivery performance."
        tool_results = {
            ToolId.OPERATIONS_OVERVIEW: ToolResult(
                tool_id=ToolId.OPERATIONS_OVERVIEW,
                status="ok",
                data={
                    "order_status_distribution": [
                        {"status": "PLACED", "count": 1},
                    ],
                },
            ),
            ToolId.DELIVERY_OVERVIEW: ToolResult(
                tool_id=ToolId.DELIVERY_OVERVIEW,
                status="ok",
                data={
                    "summary": {
                        "total_deliveries": 2,
                        "active_deliveries": 1,
                    },
                },
            ),
        }
        calls = []

        def execute_tool(tool_id, arguments, db):
            calls.append((tool_id, dict(arguments)))
            return tool_results[tool_id]

        synthesized = (
            "Summary\nOperations recorded 1 PLACED order. "
            "Delivery management reports 2 deliveries, including 1 active."
        )
        with (
            patch(
                "app.agents.orchestrator.tool_registry.execute",
                side_effect=execute_tool,
            ),
            patch.object(
                rag_service,
                "generate_response",
                return_value=synthesized,
            ) as generate_response,
        ):
            response = self.client.post("/api/rag/ask", json={"question": question})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            calls,
            [
                (ToolId.OPERATIONS_OVERVIEW, {}),
                (ToolId.DELIVERY_OVERVIEW, {"offset": 0, "limit": 50}),
            ],
        )
        self.assertEqual(response.json()["answer"], synthesized)
        prompt = generate_response.call_args.args[0]
        self.assertIn("Total deliveries: 2", prompt)
        self.assertIn("Active deliveries: 1", prompt)
        self.assertNotIn("PLACED", prompt)
        self.assertNotIn(
            "I can answer read-only questions about operations",
            response.json()["answer"],
        )

    def test_exact_partner_performance_questions_retrieve_evidence(self):
        questions = (
            "Which delivery partners need attention and why?",
            "Summarize delivery partner performance.",
        )
        tool_result = ToolResult(
            tool_id=ToolId.RAG_PARTNER_RECORDS,
            status="ok",
            data={
                "partners": [],
                "performance": [
                    {
                        "partner_code": "PARTNER-7",
                        "partner_name": "North Road",
                        "total_deliveries": 8,
                        "active_deliveries": 3,
                        "completed_deliveries": 5,
                        "breached_sla_deliveries": 2,
                        "at_risk_deliveries": 1,
                        "on_time_completed_deliveries": 3,
                        "breached_order_numbers": [
                            "SYN-ORD-104",
                            "SYN-ORD-105",
                        ],
                        "at_risk_order_numbers": ["SYN-ORD-106"],
                        "on_time_delivery_rate": 60.0,
                    },
                    {
                        "partner_code": "PARTNER-8",
                        "partner_name": "City Courier",
                        "total_deliveries": 2,
                        "active_deliveries": 0,
                        "completed_deliveries": 2,
                        "breached_sla_deliveries": 0,
                        "at_risk_deliveries": 0,
                        "on_time_completed_deliveries": 2,
                        "breached_order_numbers": [],
                        "at_risk_order_numbers": [],
                        "on_time_delivery_rate": 100.0,
                    },
                ],
            },
        )
        synthesized = (
            "Summary\nNorth Road (PARTNER-7) has a 60.0% reported on-time rate, "
            "2 in the breach count (SYN-ORD-104, SYN-ORD-105), and 1 at-risk "
            "delivery (SYN-ORD-106). Review these records; no cause is stated."
        )
        for question in questions:
            with self.subTest(question=question):
                with (
                    patch(
                        "app.agents.orchestrator.tool_registry.execute",
                        return_value=tool_result,
                    ) as execute,
                    patch.object(
                        rag_service,
                        "generate_response",
                        return_value=synthesized,
                    ) as generate_response,
                ):
                    response = self.client.post(
                        "/api/rag/ask",
                        json={"question": question},
                    )

                self.assertEqual(response.status_code, 200)
                execute.assert_called_once()
                self.assertEqual(
                    execute.call_args.args[0],
                    ToolId.RAG_PARTNER_RECORDS,
                )
                self.assertEqual(execute.call_args.args[1], {})
                answer = response.json()["answer"]
                self.assertEqual(answer, synthesized)
                self.assertNotIn(
                    "I can answer read-only questions about operations",
                    answer,
                )
                self.assertIn("North Road", answer)
                self.assertIn("SYN-ORD-104", answer)
                self.assertIn("SYN-ORD-105", answer)
                self.assertIn("SYN-ORD-106", answer)
                prompt = generate_response.call_args.args[0]
                self.assertIn(
                    "breached-SLA order numbers: SYN-ORD-104, SYN-ORD-105",
                    prompt,
                )
                self.assertIn("at-risk order numbers: SYN-ORD-106", prompt)
                normalized_prompt = " ".join(prompt.split())
                normalized_prompt = normalized_prompt.casefold()
                self.assertIn(
                    "prioritize partners with recorded breach",
                    normalized_prompt,
                )
                self.assertIn(
                    "recommend review of the highest-priority",
                    normalized_prompt,
                )

    def test_delivery_overview_uses_delivery_and_sla_evidence_without_inventory(self):
        question = "Give me an overview of current delivery performance."
        result = mixed_delivery_evidence_result()
        answer = (
            "Summary\n"
            "There are 10 deliveries: 6 completed and 4 active. "
            "Two are SLA-breached and 3 are approaching their deadline. "
            "Four of 6 completed deliveries were on time (66.7%)."
        )
        with (
            patch.object(rag_service, "orchestrate", return_value=result),
            patch.object(
                rag_service,
                "generate_response",
                return_value=answer,
            ) as generate_response,
        ):
            response = self.client.post(
                "/api/rag/ask",
                json={"question": question},
            )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["answer"].startswith(answer))
        self.assertIn("Only partial operational evidence", response.json()["answer"])
        prompt = generate_response.call_args.args[0]
        self.assertIn("Total deliveries: 10", prompt)
        self.assertIn("SLA-breached deliveries: 2", prompt)
        self.assertIn("Approaching-deadline deliveries", prompt)
        self.assertIn("Calculated on-time share of completed deliveries: 66.7%", prompt)
        self.assertIn("SLA-classification counts on returned rows only", prompt)
        self.assertNotIn("WH-SECRET", prompt)
        self.assertNotIn("Warehouse Details", prompt)
        self.assertNotIn("12345", prompt)

    def test_delivery_overview_fallback_is_delivery_scoped_and_explains_denominator(self):
        result = mixed_delivery_evidence_result()
        with (
            patch.object(rag_service, "orchestrate", return_value=result),
            patch.object(
                rag_service,
                "generate_response",
                side_effect=GeminiServiceError("provider unavailable"),
            ),
        ):
            answer = rag_service.answer_operations_question(
                "Give me an overview of current delivery performance.",
                db=object(),
            )

        self.assertIn("Total deliveries: 10", answer)
        self.assertIn("Completed: 6", answer)
        self.assertIn("SLA-breached: 2", answer)
        self.assertIn("Approaching deadline (at-risk): 3", answer)
        self.assertIn("66.7% (4 / 6)", answer)
        self.assertIn("Delivery rows are paginated.", answer)
        self.assertNotIn("Warehouse Details", answer)
        self.assertNotIn("WH-SECRET", answer)
        self.assertNotIn("12345", answer)
        self.assertNotIn("Evidence kind:", answer)
        self.assertNotIn("Source tool:", answer)

    def test_partner_attention_ranks_concerns_and_separates_low_volume(self):
        result = mixed_delivery_evidence_result()
        with (
            patch.object(rag_service, "orchestrate", return_value=result),
            patch.object(
                rag_service,
                "generate_response",
                side_effect=GeminiServiceError("provider unavailable"),
            ),
        ):
            answer = rag_service.answer_operations_question(
                "Which delivery partners need attention and why?",
                db=object(),
            )

        priority_index = answer.index("Priority Carrier (PARTNER-B)")
        regional_index = answer.index("Regional Express (PARTNER-A)")
        individual_heading_index = answer.index(
            "Insufficient-volume partners with recorded concerns:"
        )
        one_off_index = answer.index("One-off Courier (PARTNER-LOW)")
        self.assertLess(priority_index, regional_index)
        self.assertLess(regional_index, individual_heading_index)
        self.assertLess(individual_heading_index, one_off_index)
        self.assertIn("SYN-ORD-205", answer)
        self.assertIn("SYN-ORD-206", answer)
        self.assertIn("Review recorded SLA-breached delivery records for Priority Carrier", answer)
        self.assertIn("not a partner trend", answer)
        self.assertIn("The available evidence does not establish the cause.", answer)
        self.assertNotIn("Warehouse Details", answer)
        self.assertNotIn("Evidence kind:", answer)

    def test_unsupported_causal_claim_and_partial_evidence_use_grounded_fallback(self):
        result = grounded_result(
            status="partial",
            evidence=[
                observed_fact("order_id", "30000000-0000-0000-0000-000000000912"),
                observed_fact("order_number", "ORD-912"),
                observed_fact("sla_status", "BREACHED"),
            ],
            warnings=["Partner performance data is unavailable."],
        )
        with (
            patch.object(rag_service, "orchestrate", return_value=result),
            patch.object(
                rag_service,
                "generate_response",
                return_value=(
                    "The delivery was delayed because severe weather caused "
                    "a routing problem."
                ),
            ),
        ):
            answer = rag_service.answer_operations_question(
                "Why is ORD-912 late?",
                db=object(),
            )

        self.assertIn("ORD-912", answer)
        self.assertIn("BREACHED", answer)
        self.assertIn("Evidence Limitations", answer)
        self.assertIn("Partner performance data is unavailable.", answer)
        self.assertIn("cause", answer.lower())
        self.assertNotIn("weather", answer.lower())
        self.assertNotIn("routing problem", answer.lower())

    def test_empty_records_are_reported_without_generation(self):
        with (
            patch.object(
                rag_service,
                "orchestrate",
                return_value=grounded_result(
                    status="not_found",
                    answer="No operational records were found.",
                ),
            ),
            patch.object(rag_service, "generate_response") as generate_response,
        ):
            response = self.client.post(
                "/api/rag/ask",
                json={"question": "Show current delivery performance."},
            )

        self.assertEqual(response.status_code, 200)
        self.assertIn("No operational records", response.json()["answer"])
        generate_response.assert_not_called()

    def test_prompt_and_system_instruction_constrain_unsupported_conclusions(self):
        records = [{
            "order_id": str(uuid4()),
            "order_number": "ORD-TEST-2",
            "order_status": "PENDING",
            "delivery_status": "ASSIGNED",
            "sla_status": "BREACHED",
            "promised_delivery_at": "2025-01-01T10:00:00+00:00",
            "delivered_at": None,
            "minutes_overdue": 30,
            "minutes_remaining": None,
            "partner_name": "Test Partner",
        }]

        with (
            patch.object(
                rag_service,
                "orchestrate",
                return_value=grounded_result(
                    evidence=[
                        observed_fact("order_id", records[0]["order_id"]),
                        observed_fact("order_number", records[0]["order_number"]),
                        observed_fact("sla_status", records[0]["sla_status"]),
                        observed_fact(
                            "promised_delivery_at",
                            records[0]["promised_delivery_at"],
                        ),
                        observed_fact("delivered_at", records[0]["delivered_at"]),
                    ],
                ),
            ),
            patch.object(
                rag_service,
                "generate_response",
                return_value="Grounded response",
            ) as generate_response,
        ):
            rag_service.answer_operations_question(
                "Give me an overview of current delivery performance.",
                db=object(),
            )

        prompt = generate_response.call_args.args[0]
        grounding_requirements = (
            "Do not invent figures, causes, statuses, events, SOPs, GPS information",
            "A predicted fact is not an observed status.",
            "A breached or overdue SLA establishes only the recorded status and timing.",
            "Partner availability does not establish partner capacity.",
            "Never use total deliveries as the denominator.",
            "recommendation to the relevant supplied record",
        )
        for requirement in grounding_requirements:
            with self.subTest(requirement=requirement):
                self.assertIn(requirement, prompt)

        system_requirements = (
            "Never attribute its absence to a data-entry failure",
            "SLA statuses and exception statuses are separate fields",
            "Explicitly acknowledge information that is unavailable",
            "Do not describe it as a stall, delivery execution issue",
            "A missing timestamp alone is not evidence of a tracking-system failure",
            "Tie recommendations to the supplied Order ID UUID",
        )
        for requirement in system_requirements:
            with self.subTest(system_requirement=requirement):
                self.assertIn(requirement, SYSTEM_INSTRUCTION)

        context = rag_service.build_delivery_context(records)
        self.assertIn("actual delivery not recorded", context)
        self.assertIn("Cause information", context)

    def test_fallback_recommendation_is_tied_to_breached_record(self):
        order_id = str(uuid4())
        records = [{
            "order_id": order_id,
            "order_number": "ORD-TEST-3",
            "sla_status": "BREACHED",
            "promised_delivery_at": "2025-01-01T10:00:00+00:00",
            "delivered_at": None,
        }]

        with (
            patch.object(
                rag_service,
                "orchestrate",
                return_value=grounded_result(
                    evidence=[
                        observed_fact("order_id", order_id),
                        observed_fact("order_number", records[0]["order_number"]),
                        observed_fact("sla_status", records[0]["sla_status"]),
                        observed_fact(
                            "promised_delivery_at",
                            records[0]["promised_delivery_at"],
                        ),
                        observed_fact("delivered_at", records[0]["delivered_at"]),
                    ],
                ),
            ),
            patch.object(
                rag_service,
                "generate_response",
                return_value=f"Order {order_id} is DELIVERED.",
            ),
        ):
            response = rag_service.answer_operations_question(
                "Show current delivery performance.",
                db=object(),
            )

        self.assertIn(order_id, response)
        self.assertIn("ORD-TEST-3", response)
        self.assertIn(
            "SLA classifications among returned rows: BREACHED: 1",
            response,
        )
        self.assertIn("cause", response.lower())
        self.assertNotIn("DELIVERED", response)
        self.assertNotIn("tracking-system failure", response)
        self.assertNotIn("Evidence kind:", response)

    def test_partial_evidence_is_disclosed_in_grounded_synthesis(self):
        with (
            patch.object(
                rag_service,
                "orchestrate",
                return_value=grounded_result(
                    status="partial",
                    evidence=[observed_fact("delivery_status", "IN_TRANSIT")],
                    warnings=["Partner performance data is unavailable."],
                ),
            ),
            patch.object(
                rag_service,
                "generate_response",
                return_value="The delivery status is IN_TRANSIT.",
            ) as generate_response,
        ):
            response = rag_service.answer_operations_question(
                "What is the delivery status?",
                db=object(),
            )

        self.assertIn("The delivery status is IN_TRANSIT.", response)
        self.assertIn("Evidence Limitations", response)
        self.assertIn("Partner performance data is unavailable.", response)
        self.assertNotIn("Evidence kind:", response)
        prompt = generate_response.call_args.args[0]
        self.assertIn("Evidence limitation:", prompt)
        self.assertIn("Partner performance data is unavailable.", prompt)

    def test_pick_pack_fields_are_excluded_but_approved_evidence_reaches_prompt(self):
        retrieved_at = datetime.now(timezone.utc)
        tool_results = (
            ToolResult(
                tool_id=ToolId.OPERATIONS_OVERVIEW,
                status="ok",
                data={
                    "order_status_distribution": [
                        {"status": "PLACED", "count": 4},
                    ],
                    "warehouses": [
                        {
                            "warehouse_code": "WH-8",
                            "warehouse_name": "North Warehouse",
                            "city": "Example City",
                            "order_count": 4,
                            "task_count": 997,
                            "open_task_count": 998,
                            "task_status_counts": {"PICK": {"PENDING": 999}},
                            "inventory_records": 1,
                            "available_units": 12,
                            "reserved_units": 3,
                            "zero_available_records": 0,
                        },
                    ],
                    "pick_pack_progress": [
                        {
                            "task_type": "PACK",
                            "total": 996,
                            "status_counts": {"COMPLETED": 996},
                            "task_id": "TASK-SECRET-996",
                        },
                    ],
                    "fulfillment_workload": {
                        "total_tasks": 995,
                        "pending_tasks": 994,
                        "in_progress_tasks": 0,
                        "completed_tasks": 1,
                        "open_tasks_by_warehouse": [],
                    },
                    "inventory_summary": {
                        "inventory_records": 1,
                        "available_units": 12,
                        "reserved_units": 3,
                        "zero_available_records": 0,
                        "shortage_signal": "No reorder threshold is recorded.",
                    },
                    "daily_activity": [
                        {
                            "date": "2026-12-12",
                            "orders_created": 4,
                            "tasks_created": 993,
                        },
                    ],
                    "data_limitations": [
                        "Warehouse workload is grouped from orders and pick/pack tasks.",
                        "Daily activity counts record creation dates, not status transitions.",
                    ],
                },
            ),
            ToolResult(
                tool_id=ToolId.SLA_RISK_PREDICTIONS,
                status="ok",
                data={
                    "model_identifier": "synthetic_sla_risk_v1",
                    "model_version": "artifact-revision-7",
                    "prediction_point": "pack_completion",
                    "threshold": 0.5,
                    "experimental_notice": (
                        "Experimental SLA risk model trained on synthetic data only."
                    ),
                    "predictions": [
                        {
                            "order_id": "30000000-0000-0000-0000-000000000088",
                            "order_number": "SYN-ORD-880",
                            "predicted_breach": True,
                            "breach_probability": 0.8,
                            "prediction_timestamp": "2026-12-12T10:00:00+00:00",
                        }
                    ],
                },
                evidence=[
                    EvidenceFact(
                        source_tool=ToolId.SLA_RISK_PREDICTIONS,
                        record_type="sla_risk_prediction",
                        record_id="TASK-SECRET-SLA-1",
                        field="predicted_breach",
                        value=True,
                        kind="observed",
                        source_service="sla_risk_service.predict_sla_risk",
                        retrieved_at=retrieved_at,
                    ),
                    EvidenceFact(
                        source_tool=ToolId.OPERATIONS_OVERVIEW,
                        record_type="fulfillment_workload",
                        record_id="WH-9",
                        field="summary",
                        value="TASK-WORKLOAD-SECRET",
                        kind="observed",
                        source_service="sla_risk_service.predict_sla_risk",
                        retrieved_at=retrieved_at,
                    ),
                    EvidenceFact(
                        source_tool=ToolId.RAG_PARTNER_RECORDS,
                        record_type="warehouse",
                        record_id="WH-9",
                        field="warehouse_summary",
                        value={
                            "order_count": 4,
                            "task_count": 9,
                            "task_identifier": "TASK-SECRET-NESTED",
                        },
                        kind="observed",
                        source_service="sla_risk_service.predict_sla_risk",
                        retrieved_at=retrieved_at,
                    ),
                ],
            ),
            ToolResult(
                tool_id=ToolId.RAG_DELIVERY_RECORDS,
                status="ok",
                data=[{
                    "order_id": "30000000-0000-0000-0000-000000000087",
                    "order_number": "SYN-ORD-870",
                    "delivery_status": "IN_TRANSIT",
                    "sla_status": "AT_RISK",
                }],
            ),
            ToolResult(
                tool_id=ToolId.EXCEPTIONS_FOR_SCOPE,
                status="ok",
                data=[{
                    "exception_id": "EXC-870",
                    "order_id": "30000000-0000-0000-0000-000000000087",
                    "order_number": "SYN-ORD-870",
                    "exception_type": "DELIVERY_DELAY",
                    "exception_status": "OPEN",
                }],
            ),
            ToolResult(
                tool_id=ToolId.RAG_PARTNER_RECORDS,
                status="partial",
                data={
                    "partners": [{
                        "partner_code": "PARTNER-870",
                        "partner_name": "North Road",
                        "availability_status": "AVAILABLE",
                        "total_deliveries": 5,
                    }],
                    "performance": None,
                },
            ),
        )
        evidence = [
            fact
            for result in tool_results
            for fact in evidence_from_tool_result(result, retrieved_at)
        ]
        evidence.extend([
            EvidenceFact(
                source_tool=ToolId.SLA_ORDERS,
                record_type="sla_order",
                record_id="30000000-0000-0000-0000-000000000089",
                field="order_number",
                value="SLA-ORD-889",
                kind="observed",
                source_service="sla_route.get_orders_sla",
                retrieved_at=retrieved_at,
            ),
            EvidenceFact(
                source_tool=ToolId.DELIVERY_OVERVIEW,
                record_type="delivery_summary",
                record_id=None,
                field="summary.total_deliveries",
                value=6,
                kind="computed",
                source_service=(
                    "delivery_management_service.get_delivery_management_overview"
                ),
                retrieved_at=retrieved_at,
                derivation=(
                    "Calculated or aggregated by "
                    "delivery_management_service.get_delivery_management_overview."
                ),
            ),
            EvidenceFact(
                source_tool=ToolId.OPERATIONS_OVERVIEW,
                record_type="operations_overview",
                record_id=None,
                field="unrecognized_aggregate",
                value=987654321,
                kind="computed",
                source_service="operations_service.get_operations_overview",
                retrieved_at=retrieved_at,
                derivation="Aggregated by operations_service.get_operations_overview.",
            ),
        ])
        result = grounded_result(
            status="partial",
            evidence=evidence,
            warnings=["Partner performance data is unavailable."],
        )
        with (
            patch.object(rag_service, "orchestrate", return_value=result),
            patch.object(
                rag_service,
                "generate_response",
                return_value="Verified operational data is available.",
            ) as generate_response,
        ):
            rag_service.answer_operations_question(
                "Give me an overview of current operations.",
                db=object(),
            )

        prompt = generate_response.call_args.args[0]
        for forbidden in (
            "TASK-SECRET-996",
            "pick_pack_progress",
            "fulfillment_workload",
            "task_status_counts",
            "tasks_created",
            "open_tasks_by_warehouse",
            "997",
            "998",
            "999",
            "993",
            "994",
            "995",
            "996",
            "unrecognized_aggregate",
            "987654321",
            "TASK-SECRET-SLA-1",
            "TASK-WORKLOAD-SECRET",
            "TASK-SECRET-NESTED",
            "WH-9",
            "task_count",
            "Warehouse workload is grouped",
        ):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, prompt)

        for approved in (
            "PLACED",
            "Calculated Orders: 4",
            "Calculated Available units: 12",
            "Calculated Orders created: 4",
            "SYN-ORD-870",
            "SLA-ORD-889",
            "Calculated Total deliveries: 6",
            "IN_TRANSIT",
            "AT_RISK",
            "EXC-870",
            "OPEN",
            "PARTNER-870",
            "North Road",
            "AVAILABLE",
            "30000000-0000-0000-0000-000000000088",
            "Experimental prediction",
            "Model synthetic_sla_risk_v1 version artifact-revision-7",
            "prediction point pack_completion",
        ):
            with self.subTest(approved=approved):
                self.assertIn(approved, prompt)
        self.assertIn("Partner performance data is unavailable.", prompt)
        self.assertNotIn("Evidence kind:", prompt)
        self.assertNotIn("Source tool:", prompt)
        self.assertNotIn("Retrieved at:", prompt)

    def test_hindi_and_telugu_integrity_fallback_localizes_context_and_warnings(self):
        cases = (
            (
                "hi",
                "SYN-ORD-871",
                "सारांश",
                "पार्टनर प्रदर्शन डेटा उपलब्ध नहीं है।",
                "कुछ अनुरोधित परिचालन डेटा उपलब्ध नहीं है।",
            ),
            (
                "te",
                "SYN-ORD-872",
                "సారాంశం",
                "పార్ట్నర్ పనితీరు సమాచారం అందుబాటులో లేదు.",
                "అభ్యర్థించిన కొంత కార్యాచరణ సమాచారం అందుబాటులో లేదు.",
            ),
        )
        for (
            language,
            order_number,
            fallback_title,
            localized_warning,
            generic_warning,
        ) in cases:
            with self.subTest(language=language):
                result = grounded_result(
                    status="partial",
                    evidence=[
                        observed_fact(
                            "order_id",
                            "30000000-0000-0000-0000-000000000871",
                        ),
                        observed_fact("order_number", order_number),
                        observed_fact("delivery_status", "IN_TRANSIT"),
                        observed_fact("sla_status", "AT_RISK"),
                        exception_fact(
                            "exception_id",
                            f"EXC-{order_number[-3:]}",
                            f"EXC-{order_number[-3:]}",
                        ),
                        exception_fact(
                            "exception_status",
                            "OPEN",
                            f"EXC-{order_number[-3:]}",
                        ),
                        observed_fact("partner_name", "North Road"),
                        observed_fact(
                            "promised_delivery_at",
                            "2026-12-12T10:30:00+00:00",
                        ),
                        EvidenceFact(
                            source_tool=ToolId.OPERATIONS_OVERVIEW,
                            record_type="inventory_summary",
                            record_id=None,
                            field="inventory_summary.available_units",
                            value=17,
                            kind="computed",
                            source_service=(
                                "operations_service.get_operations_overview"
                            ),
                            retrieved_at=datetime.now(timezone.utc),
                            derivation=(
                                "Calculated or aggregated by "
                                "operations_service.get_operations_overview."
                            ),
                        ),
                    ],
                    warnings=[
                        "Partner performance data is unavailable.",
                        "Unrecognized upstream diagnostic: private details.",
                    ],
                )
                with (
                    patch.object(rag_service, "orchestrate", return_value=result),
                    patch.object(
                        rag_service,
                        "generate_response",
                        return_value=f"Order {order_number} is DELIVERED.",
                    ),
                ):
                    response = rag_service.answer_operations_question(
                        f"Show the order status for {order_number}.",
                        db=object(),
                        language=language,
                    )

                for localized_label in (
                    fallback_title,
                    localized_warning,
                    generic_warning,
                ):
                    with self.subTest(label=localized_label):
                        self.assertIn(localized_label, response)
                self.assertIn(order_number, response)
                self.assertIn("30000000-0000-0000-0000-000000000871", response)
                self.assertIn(f"EXC-{order_number[-3:]}", response)
                self.assertIn("North Road", response)
                self.assertIn("2026-12-12T10:30:00+00:00", response)
                self.assertIn("17", response)
                self.assertIn("IN_TRANSIT", response)
                self.assertIn("AT_RISK", response)
                self.assertIn("OPEN", response)
                self.assertNotIn("Evidence kind:", response)
                self.assertNotIn("Source tool:", response)
                self.assertNotIn("Retrieved at:", response)
                self.assertNotIn("Derivation:", response)
                self.assertNotIn("Partner performance data is unavailable.", response)
                self.assertNotIn("Unrecognized upstream diagnostic", response)
                self.assertNotIn("private details", response)
                self.assertNotIn("DELIVERED", response)

    def test_prediction_without_model_version_is_not_synthesized_as_verified(self):
        explicit_warning = (
            "Experimental SLA predictions are unavailable because model "
            "provenance is incomplete."
        )
        with (
            patch.object(
                rag_service,
                "orchestrate",
                return_value=grounded_result(
                    status="unavailable",
                    answer=explicit_warning,
                    confidence_basis=[
                        "SLA prediction provenance is incomplete; "
                        "prediction cannot be verified."
                    ],
                ),
            ),
            patch.object(rag_service, "generate_response") as generate_response,
        ):
            response = rag_service.answer_operations_question(
                "Predict which orders may breach SLA.",
                db=object(),
            )

        self.assertEqual(response, explicit_warning)
        generate_response.assert_not_called()

    def test_empty_question_is_rejected_by_route(self):
        response = self.client.post(
            "/api/rag/ask",
            json={"question": "   "},
        )

        self.assertEqual(response.status_code, 422)


if __name__ == "__main__":
    unittest.main()
