import unittest
from datetime import datetime, timezone

from app.agents.contracts import EvidenceFact, ToolId, ToolResult
from app.agents.evidence import (
    EvidenceAdapterError,
    PredictionProvenanceUnavailable,
    evidence_from_tool_result,
    filter_evidence_for_synthesis,
)


class AgentEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.retrieved_at = datetime(2026, 12, 12, 12, 0, tzinfo=timezone.utc)

    def test_delivery_evidence_preserves_observed_and_computed_provenance(self):
        result = ToolResult(
            tool_id=ToolId.RAG_DELIVERY_RECORDS,
            status="ok",
            data=[
                {
                    "order_id": "30000000-0000-0000-0000-000000000001",
                    "delivery_id": "40000000-0000-0000-0000-000000000001",
                    "order_number": "SYN-ORD-100",
                    "order_status": "PLACED",
                    "sla_status": "AT_RISK",
                    "minutes_remaining": 30,
                    "minutes_overdue": 0,
                }
            ],
        )

        facts = evidence_from_tool_result(result, self.retrieved_at)
        by_field = {fact.field: fact for fact in facts}

        self.assertEqual(by_field["order_status"].kind, "observed")
        self.assertEqual(
            by_field["delivery_id"].value,
            "40000000-0000-0000-0000-000000000001",
        )
        self.assertEqual(by_field["delivery_id"].kind, "observed")
        self.assertEqual(by_field["sla_status"].kind, "computed")
        self.assertIn("calculate", by_field["sla_status"].derivation)
        self.assertEqual(
            by_field["order_number"].source_service,
            "retrieval_service.retrieve_delivery_data",
        )
        self.assertEqual(
            by_field["sla_status"].record_id,
            "30000000-0000-0000-0000-000000000001",
        )
        self.assertEqual(by_field["sla_status"].retrieved_at, self.retrieved_at)

    def test_sla_order_evidence_keeps_additive_delivery_identity(self):
        result = ToolResult(
            tool_id=ToolId.SLA_ORDERS,
            status="ok",
            data={
                "total_orders": 1,
                "orders": [
                    {
                        "order_id": "30000000-0000-0000-0000-000000000001",
                        "delivery_id": "40000000-0000-0000-0000-000000000001",
                        "order_number": "SYN-ORD-100",
                        "order_status": "IN_PROGRESS",
                        "promised_delivery_at": "2026-12-13T12:00:00+00:00",
                        "delivered_at": None,
                        "sla_status": "UNKNOWN",
                        "minutes_remaining": None,
                        "minutes_overdue": None,
                    }
                ],
            },
        )

        facts = evidence_from_tool_result(result, self.retrieved_at)
        delivery_identity = next(
            fact for fact in facts if fact.field == "delivery_id"
        )

        self.assertEqual(
            delivery_identity.value,
            "40000000-0000-0000-0000-000000000001",
        )
        self.assertIn(
            delivery_identity,
            filter_evidence_for_synthesis(facts),
        )

    def test_delivery_overview_exposes_split_sla_and_workload_metrics_as_computed(self):
        result = ToolResult(
            tool_id=ToolId.DELIVERY_OVERVIEW,
            status="ok",
            data={
                "summary": {
                    "late_completed_deliveries": 2,
                    "currently_overdue_deliveries": 3,
                    "assigned_active_deliveries": 4,
                },
            },
        )

        facts = evidence_from_tool_result(result, self.retrieved_at)
        by_field = {fact.field: fact for fact in facts}

        for field, expected in (
            ("summary.late_completed_deliveries", 2),
            ("summary.currently_overdue_deliveries", 3),
            ("summary.assigned_active_deliveries", 4),
        ):
            with self.subTest(field=field):
                self.assertIn(field, by_field)
                self.assertEqual(by_field[field].value, expected)
                self.assertEqual(by_field[field].kind, "computed")

    def test_delivery_overview_exposes_valid_p2_6_1_fields_as_computed(self):
        result = ToolResult(
            tool_id=ToolId.DELIVERY_OVERVIEW,
            status="ok",
            data={
                "summary": {
                    "unknown_delivery_status_deliveries": 2,
                    "unknown_sla_status_deliveries": 3,
                    "on_time_completed_deliveries": 4,
                    "missing_or_unmatched_partner_active_deliveries": 1,
                },
                "deliveries": [
                    {
                        "delivery_id": "40000000-0000-0000-0000-000000000001",
                        "order_id": "30000000-0000-0000-0000-000000000001",
                        "order_delivery_record_count": 2,
                        "order_delivery_record_index": 1,
                        "multiple_delivery_records": True,
                    }
                ],
            },
        )

        facts = evidence_from_tool_result(result, self.retrieved_at)
        by_field = {(fact.record_type, fact.field): fact for fact in facts}

        for field, expected in (
            ("summary.unknown_delivery_status_deliveries", 2),
            ("summary.unknown_sla_status_deliveries", 3),
            ("summary.on_time_completed_deliveries", 4),
            (
                "summary.missing_or_unmatched_partner_active_deliveries",
                1,
            ),
        ):
            with self.subTest(field=field):
                fact = by_field[("delivery_summary", field)]
                self.assertEqual(fact.value, expected)
                self.assertEqual(fact.kind, "computed")

        duplicate_fields = {
            fact.field: fact
            for (record_type, fact_field), fact in by_field.items()
            if record_type == "delivery" and fact_field in {
                "order_delivery_record_count",
                "order_delivery_record_index",
                "multiple_delivery_records",
            }
        }
        self.assertEqual(
            duplicate_fields["order_delivery_record_count"].value,
            2,
        )
        self.assertEqual(
            duplicate_fields["order_delivery_record_index"].value,
            1,
        )
        self.assertIs(
            duplicate_fields["multiple_delivery_records"].value,
            True,
        )

    def test_delivery_evidence_allowlist_rejects_unknown_fields(self):
        result = ToolResult(
            tool_id=ToolId.DELIVERY_OVERVIEW,
            status="ok",
            data={
                "summary": {
                    "unknown_delivery_status_deliveries": 2,
                    "unexpected_metric": 999,
                },
                "deliveries": [
                    {
                        "delivery_id": "40000000-0000-0000-0000-000000000001",
                        "unexpected_delivery_field": "secret",
                    }
                ],
            },
        )

        facts = evidence_from_tool_result(result, self.retrieved_at)
        approved = filter_evidence_for_synthesis(facts)
        fields = {fact.field for fact in approved}
        self.assertIn("summary.unknown_delivery_status_deliveries", fields)
        self.assertNotIn("summary.unexpected_metric", fields)
        self.assertNotIn("unexpected_delivery_field", fields)

    def test_legitimate_empty_records_produce_no_facts(self):
        result = ToolResult(
            tool_id=ToolId.RAG_DELIVERY_RECORDS,
            status="ok",
            data=[],
        )
        self.assertEqual(
            evidence_from_tool_result(result, self.retrieved_at),
            [],
        )

    def test_operations_overview_excludes_task_data_and_keeps_other_facts(self):
        task_fact = EvidenceFact(
            source_tool=ToolId.OPERATIONS_OVERVIEW,
            record_type="warehouse",
            record_id="WH-1",
            field="task_count",
            value=997,
            kind="computed",
            source_service="operations_service.get_operations_overview",
            retrieved_at=self.retrieved_at,
            derivation="Aggregated task count.",
        )
        workload_fact = EvidenceFact(
            source_tool=ToolId.OPERATIONS_OVERVIEW,
            record_type="fulfillment_workload",
            record_id=None,
            field="summary",
            value="TASK-WORKLOAD-SENTINEL",
            kind="computed",
            source_service="operations_service.get_operations_overview",
            retrieved_at=self.retrieved_at,
            derivation="Aggregated fulfillment workload.",
        )
        nested_fact = EvidenceFact(
            source_tool=ToolId.OPERATIONS_OVERVIEW,
            record_type="operations_overview",
            record_id=None,
            field="warehouse_summary",
            value={
                "warehouse_code": "WH-1",
                "order_count": 4,
                "task_count": 997,
            },
            kind="observed",
            source_service="operations_service.get_operations_overview",
            retrieved_at=self.retrieved_at,
        )
        limitations_fact = EvidenceFact(
            source_tool=ToolId.OPERATIONS_OVERVIEW,
            record_type="data_limitation",
            record_id=None,
            field="data_limitations",
            value=[
                "Daily activity counts record creation dates.",
                "Pick/pack task counts are excluded.",
            ],
            kind="computed",
            source_service="operations_service.get_operations_overview",
            retrieved_at=self.retrieved_at,
            derivation="Returned by operations overview.",
        )
        result = ToolResult(
            tool_id=ToolId.OPERATIONS_OVERVIEW,
            status="ok",
            data={
                "generated_at": "2026-12-12T12:00:00+00:00",
                "order_status_distribution": [
                    {"status": "PLACED", "count": 4},
                ],
                "warehouses": [
                    {
                        "warehouse_code": "WH-1",
                        "warehouse_name": "North Warehouse",
                        "city": "Example City",
                        "order_count": 4,
                        "task_count": 997,
                        "open_task_count": 998,
                        "task_status_counts": {
                            "PICK": {"PENDING": 999},
                        },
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
                    },
                ],
                "fulfillment_workload": {
                    "total_tasks": 995,
                    "pending_tasks": 994,
                    "in_progress_tasks": 0,
                    "completed_tasks": 1,
                    "open_tasks_by_warehouse": [
                        {
                            "warehouse_code": "WH-1",
                            "warehouse_name": "North Warehouse",
                            "open_task_count": 994,
                        },
                    ],
                },
                "inventory_summary": {
                    "inventory_records": 1,
                    "available_units": 12,
                    "reserved_units": 3,
                    "zero_available_records": 0,
                    "shortage_signal": "No reorder threshold is recorded.",
                },
                "zero_available_inventory": [],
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
            evidence=[task_fact, workload_fact, nested_fact, limitations_fact],
        )

        facts = evidence_from_tool_result(result, self.retrieved_at)
        represented = "\n".join(
            f"{fact.record_type} {fact.field} {fact.value}"
            for fact in facts
        )

        for forbidden in (
            "task_count",
            "open_task_count",
            "task_status_counts",
            "pick_pack_progress",
            "fulfillment_workload",
            "tasks_created",
            "PICK",
            "PACK",
            "993",
            "994",
            "995",
            "996",
            "997",
            "998",
            "999",
            "pick/pack tasks",
            "TASK-WORKLOAD-SENTINEL",
        ):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, represented)

        for approved in (
            "PLACED",
            "order_count 4",
            "warehouse_code WH-1",
            "available_units 12",
            "orders_created 4",
            "Daily activity counts",
        ):
            with self.subTest(approved=approved):
                self.assertIn(approved, represented)

    def test_sla_risk_path_filters_prebuilt_task_facts_from_any_source(self):
        prediction_metadata = {
            "model_identifier": "synthetic_sla_risk_v1",
            "model_version": "artifact-revision-7",
            "prediction_point": "pack_completion",
            "threshold": 0.5,
            "experimental_notice": (
                "Experimental SLA risk model trained on synthetic data only."
            ),
            "predictions": [
                {
                    "order_id": "30000000-0000-0000-0000-000000000003",
                    "order_number": "SYN-ORD-102",
                    "predicted_breach": True,
                    "breach_probability": 0.8,
                    "prediction_timestamp": "2026-12-12T10:00:00+00:00",
                }
            ],
        }
        prebuilt_task_facts = [
            EvidenceFact(
                source_tool=ToolId.SLA_RISK_PREDICTIONS,
                record_type="sla_risk_prediction",
                record_id="TASK-SECRET-1",
                field="predicted_breach",
                value=True,
                kind="observed",
                source_service="sla_risk_service.predict_sla_risk",
                retrieved_at=self.retrieved_at,
            ),
            EvidenceFact(
                source_tool=ToolId.OPERATIONS_OVERVIEW,
                record_type="fulfillment_workload",
                record_id="WH-9",
                field="summary",
                value="TASK-WORKLOAD-SECRET",
                kind="observed",
                source_service="sla_risk_service.predict_sla_risk",
                retrieved_at=self.retrieved_at,
            ),
            EvidenceFact(
                source_tool=ToolId.RAG_PARTNER_RECORDS,
                record_type="warehouse",
                record_id="WH-9",
                field="warehouse_summary",
                value={"order_count": 4, "task_count": 9},
                kind="observed",
                source_service="sla_risk_service.predict_sla_risk",
                retrieved_at=self.retrieved_at,
            ),
        ]
        result = ToolResult(
            tool_id=ToolId.SLA_RISK_PREDICTIONS,
            status="ok",
            data=prediction_metadata,
            evidence=prebuilt_task_facts,
        )

        facts = evidence_from_tool_result(result, self.retrieved_at)
        represented = "\n".join(
            f"{fact.record_type} {fact.record_id} {fact.field} {fact.value}"
            for fact in facts
        )

        self.assertEqual(len(facts), 3)
        self.assertTrue(all(fact.kind == "predicted" for fact in facts))
        self.assertEqual(facts[0].prediction.prediction_point, "pack_completion")
        self.assertEqual(facts[0].prediction.model_version, "artifact-revision-7")
        self.assertIn(
            "30000000-0000-0000-0000-000000000003",
            represented,
        )
        for forbidden in (
            "TASK-SECRET-1",
            "TASK-WORKLOAD-SECRET",
            "fulfillment_workload",
            "task_count",
            "WH-9",
        ):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, represented)

    def test_partial_partner_data_preserves_available_partner_identity(self):
        result = ToolResult(
            tool_id=ToolId.RAG_PARTNER_RECORDS,
            status="partial",
            data={
                "partners": [
                    {
                        "partner_code": "PARTNER-7",
                        "partner_name": "North Road",
                        "availability_status": "AVAILABLE",
                        "total_deliveries": 2,
                        "active_deliveries": 1,
                        "completed_deliveries": 1,
                    }
                ],
                "performance": None,
            },
            warnings=["performance data is unavailable."],
        )

        facts = evidence_from_tool_result(result, self.retrieved_at)
        values = {fact.field: fact.value for fact in facts}

        self.assertEqual(values["partner_code"], "PARTNER-7")
        self.assertEqual(values["partner_name"], "North Road")
        self.assertEqual(values["availability_status"], "AVAILABLE")
        self.assertNotIn(None, [fact.value for fact in facts if fact.field == "performance"])

    def test_prediction_evidence_requires_a_genuine_model_version(self):
        result = ToolResult(
            tool_id=ToolId.SLA_RISK_PREDICTIONS,
            status="ok",
            data={
                "model_identifier": "synthetic_sla_risk_v1",
                "prediction_point": "pack_completion",
                "threshold": 0.5,
                "experimental_notice": (
                    "Experimental model trained on synthetic data only."
                ),
                "predictions": [
                    {
                        "order_id": "30000000-0000-0000-0000-000000000002",
                        "order_number": "SYN-ORD-101",
                        "predicted_breach": True,
                        "breach_probability": 0.75,
                        "prediction_timestamp": "2026-12-12T10:00:00+00:00",
                    }
                ],
            },
        )

        with self.assertRaises(PredictionProvenanceUnavailable):
            evidence_from_tool_result(result, self.retrieved_at)

    def test_complete_prediction_metadata_is_preserved(self):
        data = {
            "model_identifier": "synthetic_sla_risk_v1",
            "model_version": "artifact-revision-7",
            "prediction_point": "pack_completion",
            "threshold": 0.5,
            "experimental_notice": (
                "Experimental SLA risk model trained on synthetic data only."
            ),
            "predictions": [
                {
                    "order_id": "30000000-0000-0000-0000-000000000003",
                    "order_number": "SYN-ORD-102",
                    "predicted_breach": True,
                    "breach_probability": 0.8,
                    "prediction_timestamp": "2026-12-12T10:00:00+00:00",
                }
            ],
        }
        result = ToolResult(
            tool_id=ToolId.SLA_RISK_PREDICTIONS,
            status="ok",
            data=data,
        )

        facts = evidence_from_tool_result(result, self.retrieved_at)

        self.assertEqual({fact.kind for fact in facts}, {"predicted"})
        self.assertEqual(
            {fact.field for fact in facts},
            {"predicted_breach", "breach_probability", "prediction_timestamp"},
        )
        for fact in facts:
            self.assertEqual(fact.prediction.model_version, "artifact-revision-7")
            self.assertEqual(fact.prediction.threshold, 0.5)
            self.assertTrue(fact.prediction.is_experimental)
            self.assertIn("synthetic", fact.prediction.notice)

    def test_evidence_timestamp_must_be_timezone_aware(self):
        result = ToolResult(
            tool_id=ToolId.RAG_DELIVERY_RECORDS,
            status="ok",
            data=[],
        )
        with self.assertRaises(EvidenceAdapterError):
            evidence_from_tool_result(
                result,
                datetime(2026, 12, 12, 12, 0),
            )

    def test_malformed_prediction_is_rejected(self):
        result = ToolResult(
            tool_id=ToolId.SLA_RISK_PREDICTIONS,
            status="ok",
            data={
                "model_identifier": "synthetic_sla_risk_v1",
                "model_version": "artifact-revision-7",
                "prediction_point": "pack_completion",
                "threshold": 0.5,
                "experimental_notice": (
                    "Experimental model trained on synthetic data only."
                ),
                "predictions": [
                    {
                        "order_id": "30000000-0000-0000-0000-000000000003",
                        "order_number": "SYN-ORD-102",
                        "predicted_breach": "yes",
                        "breach_probability": 1.4,
                        "prediction_timestamp": "2026-12-12T10:00:00+00:00",
                    }
                ],
            },
        )

        with self.assertRaises(EvidenceAdapterError):
            evidence_from_tool_result(result, self.retrieved_at)


if __name__ == "__main__":
    unittest.main()
