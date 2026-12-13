import unittest
from datetime import datetime, timezone
from unittest.mock import Mock, patch
from uuid import uuid4

from app.agents.contracts import ToolId, ToolResult
from app.agents.tool_registry import (
    InvalidToolArgumentsError,
    ReadOnlyToolRegistry,
    ToolCall,
    UnknownToolError,
)


def valid_operations_response():
    activity_days = [
        {
            "date": f"2026-12-{day:02d}",
            "orders_created": 0,
            "tasks_created": 0,
        }
        for day in range(6, 13)
    ]
    return {
        "generated_at": "2026-12-12T12:00:00+00:00",
        "order_status_distribution": [],
        "warehouses": [],
        "pick_pack_progress": [],
        "fulfillment_workload": {
            "total_tasks": 0,
            "pending_tasks": 0,
            "in_progress_tasks": 0,
            "completed_tasks": 0,
            "open_tasks_by_warehouse": [],
        },
        "inventory_summary": {
            "inventory_records": 0,
            "available_units": 0,
            "reserved_units": 0,
            "zero_available_records": 0,
            "shortage_signal": "No reorder threshold is recorded.",
        },
        "zero_available_inventory": [],
        "daily_activity": activity_days,
        "data_limitations": [
            "Warehouse workload uses orders and linked pick/pack tasks.",
            "Daily activity records creation dates, not status transitions.",
            "No reorder threshold, stockout cause, or fulfillment cause is recorded.",
        ],
    }


def valid_sla_orders_response():
    return {
        "total_orders": 1,
        "orders": [
            {
                "order_id": str(uuid4()),
                "order_number": "SYN-ORD-1",
                "order_status": "IN_PROGRESS",
                "promised_delivery_at": "2026-12-12T12:00:00+00:00",
                "delivered_at": None,
                "sla_status": "ON_TIME",
                "minutes_remaining": 60,
                "minutes_overdue": 0,
                "order_delivery_record_count": 1,
                "order_delivery_record_index": 1,
                "multiple_delivery_records": False,
            }
        ],
    }


def valid_sla_risk_response():
    return {
        "model_identifier": "synthetic_sla_risk_v1",
        "prediction_point": "pack_completion",
        "threshold": 0.5,
        "total_orders_examined": 0,
        "scored": 0,
        "skipped": 0,
        "skipped_reason_counts": {},
        "predictions": [],
        "experimental_notice": "Experimental synthetic-data prediction.",
    }


def valid_delivery_overview_response(offset=0, limit=50):
    return {
        "generated_at": "2026-12-12T12:00:00+00:00",
        "summary": {
            "total_riders": 0,
            "available_riders": 0,
            "total_deliveries": 0,
            "active_deliveries": 0,
            "completed_deliveries": 0,
            "on_time_completed_deliveries": 0,
            "sla_breached_deliveries": 0,
            "late_completed_deliveries": 0,
            "currently_overdue_deliveries": 0,
            "approaching_deadline_deliveries": 0,
            "unknown_delivery_status_deliveries": 0,
            "unknown_sla_status_deliveries": 0,
            "unassigned_active_deliveries": 0,
            "assigned_active_deliveries": 0,
            "missing_or_unmatched_partner_active_deliveries": 0,
        },
        "partners": [],
        "deliveries": [],
        "pagination": {
            "offset": offset,
            "limit": limit,
            "total_records": 0,
            "has_more": False,
        },
        "operational_insights": [
            {"type": "sla_breached", "count": 0, "order_numbers": []},
            {
                "type": "approaching_deadline",
                "count": 0,
                "order_numbers": [],
            },
            {"type": "unassigned_active", "count": 0, "order_numbers": []},
        ],
        "data_limitations": [
            "Rider availability is the stored status.",
            "Live location, capacity, and delay causes are not recorded.",
        ],
    }


def valid_exception_record():
    return {
        "exception_id": "exception-1",
        "order_id": str(uuid4()),
        "order_number": "SYN-ORD-1",
        "exception_type": "TRANSIT_DELAY",
        "severity": "MEDIUM",
        "description": "Recorded exception.",
        "exception_status": "OPEN",
        "detected_at": "2026-12-12T12:00:00+00:00",
        "resolved_at": None,
    }


def valid_delivery_record():
    return {
        "order_id": str(uuid4()),
        "order_number": "SYN-ORD-1",
        "order_status": "IN_PROGRESS",
        "delivery_status": "IN_TRANSIT",
        "promised_delivery_at": "2026-12-12T12:00:00+00:00",
        "delivered_at": None,
        "sla_status": "ON_TIME",
        "minutes_remaining": 60,
        "minutes_overdue": 0,
        "order_delivery_record_count": 1,
        "order_delivery_record_index": 1,
        "multiple_delivery_records": False,
        "partner_code": "PARTNER-1",
        "partner_name": "Partner One",
    }


def valid_partner_record():
    return {
        "partner_code": "PARTNER-1",
        "partner_name": "Partner One",
        "availability_status": "AVAILABLE",
        "total_deliveries": 1,
        "active_deliveries": 1,
        "completed_deliveries": 0,
    }


def valid_partner_performance_record():
    return {
        **valid_partner_record(),
        "breached_sla_deliveries": 0,
        "at_risk_deliveries": 0,
        "on_time_completed_deliveries": 0,
        "breached_order_numbers": [],
        "at_risk_order_numbers": [],
        "on_time_delivery_rate": None,
    }


class ReadOnlyToolRegistryTests(unittest.TestCase):
    def setUp(self):
        self.registry = ReadOnlyToolRegistry()
        self.db = Mock()

    def test_exactly_the_seven_approved_tools_are_registered(self):
        self.assertEqual(
            set(self.registry.registered_tool_ids),
            {
                ToolId.OPERATIONS_OVERVIEW,
                ToolId.SLA_ORDERS,
                ToolId.SLA_RISK_PREDICTIONS,
                ToolId.EXCEPTIONS_FOR_SCOPE,
                ToolId.DELIVERY_OVERVIEW,
                ToolId.RAG_DELIVERY_RECORDS,
                ToolId.RAG_PARTNER_RECORDS,
            },
        )
        self.assertEqual(len(self.registry.registered_tool_ids), 7)

    def test_operations_overview_dispatches_to_service(self):
        with patch(
            "app.agents.tool_registry.operations_service.get_operations_overview",
            return_value=valid_operations_response(),
        ) as service:
            result = self.registry.execute(
                ToolId.OPERATIONS_OVERVIEW,
                {},
                self.db,
            )

        service.assert_called_once_with(self.db)
        self.assertEqual(result.status, "ok")
        self.assertEqual(result.data["fulfillment_workload"]["total_tasks"], 0)
        self.assertIsInstance(result, ToolResult)

    def test_operations_overview_accepts_valid_populated_entries(self):
        response = valid_operations_response()
        response["order_status_distribution"] = [
            {"status": "IN_PROGRESS", "count": 1}
        ]
        response["warehouses"] = [
            {
                "warehouse_code": "WH-1",
                "warehouse_name": "North",
                "city": None,
                "order_count": 1,
                "task_count": 1,
                "open_task_count": 0,
                "task_status_counts": {"PICK": {"COMPLETED": 1}},
                "inventory_records": 1,
                "available_units": 0,
                "reserved_units": 0,
                "zero_available_records": 1,
            }
        ]
        response["pick_pack_progress"] = [
            {
                "task_type": "PICK",
                "total": 1,
                "status_counts": {"COMPLETED": 1},
            }
        ]
        response["fulfillment_workload"].update({
            "total_tasks": 1,
            "completed_tasks": 1,
        })
        response["inventory_summary"].update({
            "inventory_records": 1,
            "zero_available_records": 1,
        })
        response["zero_available_inventory"] = [
            {
                "warehouse_code": "WH-1",
                "warehouse_name": "North",
                "product_code": "SKU-1",
                "product_name": "Item",
                "available_quantity": 0,
                "reserved_quantity": 0,
                "updated_at": None,
            }
        ]

        with patch(
            "app.agents.tool_registry.operations_service.get_operations_overview",
            return_value=response,
        ):
            result = self.registry.execute(
                ToolId.OPERATIONS_OVERVIEW,
                {},
                self.db,
            )

        self.assertEqual(result.status, "ok")

    def test_operations_overview_rejects_malformed_entries_and_fixed_lists(self):
        cases = []

        malformed_warehouse = valid_operations_response()
        malformed_warehouse["warehouses"] = [{"warehouse_code": "WH-1"}]
        cases.append(malformed_warehouse)

        missing_daily_field = valid_operations_response()
        missing_daily_field["daily_activity"] = [
            {"date": "2026-12-12", "orders_created": 0}
        ]
        cases.append(missing_daily_field)

        empty_daily_activity = valid_operations_response()
        empty_daily_activity["daily_activity"] = []
        cases.append(empty_daily_activity)

        empty_data_limitations = valid_operations_response()
        empty_data_limitations["data_limitations"] = []
        cases.append(empty_data_limitations)

        for response in cases:
            with self.subTest(response=response):
                with patch(
                    "app.agents.tool_registry.operations_service."
                    "get_operations_overview",
                    return_value=response,
                ):
                    result = self.registry.execute(
                        ToolId.OPERATIONS_OVERVIEW,
                        {},
                        self.db,
                    )

                self.assertEqual(result.status, "unavailable")
                self.assertEqual(result.error_code, "invalid_tool_response")

    def test_sla_orders_dispatches_to_existing_read_route_handler(self):
        promised_at = datetime(2026, 12, 12, 12, tzinfo=timezone.utc)
        with patch(
            "app.agents.tool_registry.get_orders_sla",
            return_value=valid_sla_orders_response(),
        ) as route_handler:
            result = self.registry.execute(ToolId.SLA_ORDERS, {}, self.db)

        route_handler.assert_called_once_with(db=self.db)
        self.assertEqual(result.status, "ok")
        self.assertEqual(
            result.data["orders"][0]["promised_delivery_at"],
            promised_at.isoformat(),
        )

    def test_sla_orders_accepts_additive_delivery_identity(self):
        response = valid_sla_orders_response()
        response["orders"][0]["delivery_id"] = (
            "40000000-0000-0000-0000-000000000001"
        )
        with patch(
            "app.agents.tool_registry.get_orders_sla",
            return_value=response,
        ):
            result = self.registry.execute(ToolId.SLA_ORDERS, {}, self.db)

        self.assertEqual(result.status, "ok")
        self.assertEqual(
            result.data["orders"][0]["delivery_id"],
            "40000000-0000-0000-0000-000000000001",
        )

    def test_sla_risk_predictions_dispatch_to_service(self):
        with patch(
            "app.agents.tool_registry.sla_risk_service.predict_sla_risk",
            return_value=valid_sla_risk_response(),
        ) as service:
            result = self.registry.execute(
                ToolId.SLA_RISK_PREDICTIONS,
                {},
                self.db,
            )

        service.assert_called_once_with(self.db)
        self.assertEqual(result.status, "ok")
        self.assertEqual(result.data["scored"], 0)

    def test_exceptions_for_scope_dispatches_to_retrieval_service(self):
        with patch(
            "app.agents.tool_registry.retrieval_service.retrieve_exception_data",
            return_value=[valid_exception_record()],
        ) as service:
            result = self.registry.execute(
                ToolId.EXCEPTIONS_FOR_SCOPE,
                {"order_number": "  SYN-ORD-1  "},
                self.db,
            )

        service.assert_called_once_with(
            self.db,
            order_number="SYN-ORD-1",
        )
        self.assertEqual(result.status, "ok")
        self.assertEqual(result.data[0]["exception_id"], "exception-1")

    def test_exceptions_for_scope_rejects_missing_or_blank_scope_without_querying(self):
        with patch(
            "app.agents.tool_registry.retrieval_service.retrieve_exception_data"
        ) as service:
            for arguments in (
                {},
                {"order_number": None},
                {"order_number": ""},
                {"order_number": "   "},
                {"exception_id": str(uuid4())},
            ):
                with self.subTest(arguments=arguments), self.assertRaises(
                    InvalidToolArgumentsError
                ):
                    self.registry.execute(
                        ToolId.EXCEPTIONS_FOR_SCOPE,
                        arguments,
                        self.db,
                    )

        service.assert_not_called()

    def test_empty_exception_query_is_a_valid_scoped_result(self):
        with patch(
            "app.agents.tool_registry.retrieval_service.retrieve_exception_data",
            return_value=[],
        ) as service:
            result = self.registry.execute(
                ToolId.EXCEPTIONS_FOR_SCOPE,
                {"order_number": "SYN-ORD-1"},
                self.db,
            )

        service.assert_called_once_with(
            self.db,
            order_number="SYN-ORD-1",
        )
        self.assertEqual(result.status, "ok")
        self.assertEqual(result.data, [])

    def test_delivery_overview_dispatches_validated_pagination(self):
        with patch(
            "app.agents.tool_registry.delivery_management_service."
            "get_delivery_management_overview",
            return_value=valid_delivery_overview_response(offset=5, limit=20),
        ) as service:
            result = self.registry.execute(
                ToolId.DELIVERY_OVERVIEW,
                {"offset": 5, "limit": 20},
                self.db,
            )

        service.assert_called_once_with(self.db, offset=5, limit=20)
        self.assertEqual(result.status, "ok")
        self.assertEqual(result.data["pagination"]["offset"], 5)

    def test_delivery_overview_accepts_valid_populated_entries(self):
        response = valid_delivery_overview_response()
        response["summary"].update({
            "total_riders": 1,
            "available_riders": 1,
            "total_deliveries": 1,
            "active_deliveries": 1,
        })
        response["partners"] = [valid_partner_record()]
        response["deliveries"] = [
            {
                "delivery_id": str(uuid4()),
                "order_id": str(uuid4()),
                "order_number": "SYN-ORD-1",
                "order_status": "IN_PROGRESS",
                "delivery_status": "IN_TRANSIT",
                "partner_code": "PARTNER-1",
                "partner_name": "Partner One",
                "partner_assigned": True,
                "assigned_at": "2026-12-12T10:00:00+00:00",
                "dispatched_at": None,
                "delivered_at": None,
                "promised_delivery_at": "2026-12-12T12:00:00+00:00",
                "sla_status": "ON_TIME",
                "minutes_remaining": 60,
                "minutes_overdue": 0,
                "order_delivery_record_count": 1,
                "order_delivery_record_index": 1,
                "multiple_delivery_records": False,
            }
        ]
        response["pagination"]["total_records"] = 1

        with patch(
            "app.agents.tool_registry.delivery_management_service."
            "get_delivery_management_overview",
            return_value=response,
        ):
            result = self.registry.execute(
                ToolId.DELIVERY_OVERVIEW,
                {},
                self.db,
            )

        self.assertEqual(result.status, "ok")

        response["deliveries"][0].update({
            "promised_delivery_at": None,
            "sla_status": "UNKNOWN",
            "minutes_remaining": None,
        })
        with patch(
            "app.agents.tool_registry.delivery_management_service."
            "get_delivery_management_overview",
            return_value=response,
        ):
            unclassifiable = self.registry.execute(
                ToolId.DELIVERY_OVERVIEW,
                {},
                self.db,
            )
        self.assertEqual(unclassifiable.status, "ok")

    def test_delivery_overview_validates_optional_corrected_summary_metrics(self):
        response = valid_delivery_overview_response()
        response["summary"].update({
            "completed_deliveries": 1,
            "late_completed_deliveries": 1,
            "currently_overdue_deliveries": 0,
            "assigned_active_deliveries": 2,
        })

        with patch(
            "app.agents.tool_registry.delivery_management_service."
            "get_delivery_management_overview",
            return_value=response,
        ):
            result = self.registry.execute(
                ToolId.DELIVERY_OVERVIEW,
                {},
                self.db,
            )

        self.assertEqual(result.status, "ok")
        self.assertEqual(
            result.data["summary"]["late_completed_deliveries"],
            1,
        )

        response["summary"]["currently_overdue_deliveries"] = -1
        with patch(
            "app.agents.tool_registry.delivery_management_service."
            "get_delivery_management_overview",
            return_value=response,
        ):
            malformed = self.registry.execute(
                ToolId.DELIVERY_OVERVIEW,
                {},
                self.db,
            )
        self.assertEqual(malformed.status, "unavailable")

    def test_delivery_overview_rejects_malformed_entries_and_fixed_lists(self):
        malformed_delivery = valid_delivery_overview_response()
        malformed_delivery["deliveries"] = [{"delivery_id": str(uuid4())}]

        malformed_partner = valid_delivery_overview_response()
        malformed_partner["partners"] = [{"partner_code": "PARTNER-1"}]

        empty_insights = valid_delivery_overview_response()
        empty_insights["operational_insights"] = []

        empty_limitations = valid_delivery_overview_response()
        empty_limitations["data_limitations"] = []

        for response in (
            malformed_delivery,
            malformed_partner,
            empty_insights,
            empty_limitations,
        ):
            with self.subTest(response=response):
                with patch(
                    "app.agents.tool_registry.delivery_management_service."
                    "get_delivery_management_overview",
                    return_value=response,
                ):
                    result = self.registry.execute(
                        ToolId.DELIVERY_OVERVIEW,
                        {},
                        self.db,
                    )

                self.assertEqual(result.status, "unavailable")
                self.assertEqual(result.error_code, "invalid_tool_response")

    def test_rag_delivery_records_dispatch_to_retrieval_service(self):
        with patch(
            "app.agents.tool_registry.retrieval_service.retrieve_delivery_data",
            return_value=[valid_delivery_record()],
        ) as service:
            result = self.registry.execute(
                ToolId.RAG_DELIVERY_RECORDS,
                {"order_number": "  SYN-ORD-1  "},
                self.db,
            )

        service.assert_called_once_with(
            self.db,
            order_number="SYN-ORD-1",
        )
        self.assertEqual(result.status, "ok")
        self.assertEqual(result.data[0]["order_number"], "SYN-ORD-1")

    def test_empty_delivery_query_is_valid_and_scoped_miss_is_not_found(self):
        with patch(
            "app.agents.tool_registry.retrieval_service.retrieve_delivery_data",
            return_value=[],
        ) as service:
            broad_result = self.registry.execute(
                ToolId.RAG_DELIVERY_RECORDS,
                {},
                self.db,
            )
            scoped_result = self.registry.execute(
                ToolId.RAG_DELIVERY_RECORDS,
                {"order_number": "SYN-ORD-MISSING"},
                self.db,
            )

        self.assertEqual(service.call_count, 2)
        self.assertEqual(broad_result.status, "ok")
        self.assertEqual(scoped_result.status, "not_found")
        self.assertEqual(scoped_result.data, [])

    def test_rag_partner_records_dispatch_to_existing_retrieval_services(self):
        with (
            patch(
                "app.agents.tool_registry.retrieval_service."
                "retrieve_delivery_partner_data",
                return_value=[valid_partner_record()],
            ) as partners_service,
            patch(
                "app.agents.tool_registry.retrieval_service."
                "retrieve_partner_performance_data",
                return_value=[valid_partner_performance_record()],
            ) as performance_service,
        ):
            result = self.registry.execute(
                ToolId.RAG_PARTNER_RECORDS,
                {},
                self.db,
            )

        partners_service.assert_called_once_with(self.db)
        performance_service.assert_called_once_with(self.db)
        self.assertEqual(result.status, "ok")
        self.assertEqual(result.data["partners"][0]["partner_code"], "PARTNER-1")
        self.assertEqual(result.data["partners"][0]["partner_name"], "Partner One")
        self.assertEqual(
            result.data["performance"][0]["partner_code"],
            "PARTNER-1",
        )
        self.assertEqual(
            result.data["performance"][0]["partner_name"],
            "Partner One",
        )

    def test_partner_retrieval_failure_returns_partial_result(self):
        cases = (
            (
                "retrieve_delivery_partner_data",
                "retrieve_partner_performance_data",
                {"partners": None, "performance": [valid_partner_performance_record()]},
            ),
            (
                "retrieve_partner_performance_data",
                "retrieve_delivery_partner_data",
                {"partners": [valid_partner_record()], "performance": None},
            ),
        )

        for failed_source, successful_source, expected_data in cases:
            with self.subTest(failed_source=failed_source):
                with (
                    patch(
                        "app.agents.tool_registry.logger.exception"
                    ),
                    patch(
                        f"app.agents.tool_registry.retrieval_service.{failed_source}",
                        side_effect=RuntimeError("private service detail"),
                    ) as failed,
                    patch(
                        f"app.agents.tool_registry.retrieval_service.{successful_source}",
                        return_value=(
                            [valid_partner_record()]
                            if successful_source == "retrieve_delivery_partner_data"
                            else [valid_partner_performance_record()]
                        ),
                    ) as successful,
                ):
                    result = self.registry.execute(
                        ToolId.RAG_PARTNER_RECORDS,
                        {},
                        self.db,
                    )

                failed.assert_called_once_with(self.db)
                successful.assert_called_once_with(self.db)
                self.assertEqual(result.status, "partial")
                self.assertEqual(result.data, expected_data)
                self.assertEqual(result.error_code, "partner_data_partial")
                self.assertNotIn(
                    "private service detail",
                    result.model_dump_json(),
                )

    def test_both_partner_retrieval_failures_return_unavailable(self):
        with (
            patch("app.agents.tool_registry.logger.exception"),
            patch(
                "app.agents.tool_registry.retrieval_service."
                "retrieve_delivery_partner_data",
                side_effect=RuntimeError("first failure"),
            ),
            patch(
                "app.agents.tool_registry.retrieval_service."
                "retrieve_partner_performance_data",
                side_effect=RuntimeError("second failure"),
            ),
        ):
            result = self.registry.execute(
                ToolId.RAG_PARTNER_RECORDS,
                {},
                self.db,
            )

        self.assertEqual(result.status, "unavailable")
        self.assertIsNone(result.data)
        self.assertEqual(result.error_code, "tool_execution_failed")

    def test_empty_partner_queries_are_valid(self):
        with (
            patch(
                "app.agents.tool_registry.retrieval_service."
                "retrieve_delivery_partner_data",
                return_value=[],
            ),
            patch(
                "app.agents.tool_registry.retrieval_service."
                "retrieve_partner_performance_data",
                return_value=[],
            ),
        ):
            result = self.registry.execute(
                ToolId.RAG_PARTNER_RECORDS,
                {},
                self.db,
            )

        self.assertEqual(result.status, "ok")
        self.assertEqual(result.data, {"partners": [], "performance": []})

    def test_malformed_service_outputs_are_unavailable(self):
        malformed_outputs = (
            (ToolId.OPERATIONS_OVERVIEW, None),
            (ToolId.OPERATIONS_OVERVIEW, {}),
            (ToolId.SLA_ORDERS, []),
            (
                ToolId.SLA_ORDERS,
                {"total_orders": 1, "orders": []},
            ),
            (
                ToolId.RAG_PARTNER_RECORDS,
                {"partners": {}, "performance": []},
            ),
        )

        patches = (
            patch(
                "app.agents.tool_registry.operations_service."
                "get_operations_overview",
                return_value=None,
            ),
            patch(
                "app.agents.tool_registry.operations_service."
                "get_operations_overview",
                return_value={},
            ),
            patch(
                "app.agents.tool_registry.get_orders_sla",
                return_value=[],
            ),
            patch(
                "app.agents.tool_registry.get_orders_sla",
                return_value={"total_orders": 1, "orders": []},
            ),
            patch(
                "app.agents.tool_registry.retrieval_service."
                "retrieve_delivery_partner_data",
                return_value={},
            ),
        )

        for (tool_id, _), service_patch in zip(malformed_outputs, patches):
            with self.subTest(tool_id=tool_id):
                with (
                    service_patch as service,
                    patch(
                        "app.agents.tool_registry.retrieval_service."
                        "retrieve_partner_performance_data",
                        return_value=[],
                    ),
                    patch("app.agents.tool_registry.logger.exception"),
                ):
                    result = self.registry.execute(
                        tool_id,
                        {},
                        self.db,
                    )

                service.assert_called_once()
                self.assertEqual(result.status, "unavailable")
                self.assertIsNone(result.data)
                self.assertEqual(result.error_code, "invalid_tool_response")

    def test_unknown_tool_is_rejected(self):
        with self.assertRaises(UnknownToolError):
            self.registry.execute("exceptions.create", {}, self.db)

    def test_invalid_arguments_are_rejected(self):
        with self.assertRaises(InvalidToolArgumentsError):
            self.registry.execute(
                ToolId.OPERATIONS_OVERVIEW,
                {"dispatch": True},
                self.db,
            )

        with self.assertRaises(InvalidToolArgumentsError):
            self.registry.execute(
                ToolId.DELIVERY_OVERVIEW,
                {"offset": -1},
                self.db,
            )

        with self.assertRaises(InvalidToolArgumentsError):
            self.registry.execute(
                ToolId.DELIVERY_OVERVIEW,
                {"limit": 201},
                self.db,
            )

        with self.assertRaises(InvalidToolArgumentsError):
            self.registry.execute(
                ToolId.DELIVERY_OVERVIEW,
                [],
                self.db,
            )

    def test_order_number_arguments_reject_empty_values(self):
        for tool_id in (
            ToolId.EXCEPTIONS_FOR_SCOPE,
            ToolId.RAG_DELIVERY_RECORDS,
        ):
            with self.subTest(tool_id=tool_id), self.assertRaises(
                InvalidToolArgumentsError
            ):
                self.registry.execute(
                    tool_id,
                    {"order_number": "   "},
                    self.db,
                )

    def test_tool_failure_is_returned_explicitly(self):
        with patch(
            "app.agents.tool_registry.operations_service.get_operations_overview",
            side_effect=RuntimeError("service failed"),
        ), patch("app.agents.tool_registry.logger.exception"):
            result = self.registry.execute(
                ToolId.OPERATIONS_OVERVIEW,
                {},
                self.db,
            )

        self.assertEqual(result.tool_id, ToolId.OPERATIONS_OVERVIEW)
        self.assertEqual(result.status, "unavailable")
        self.assertIsNone(result.data)
        self.assertEqual(result.error_code, "tool_execution_failed")
        self.assertNotIn("service failed", result.model_dump_json())

    def test_registry_contains_no_write_capable_tool_specs(self):
        self.assertEqual(
            set(self.registry.specs),
            set(self.registry.registered_tool_ids),
        )
        self.assertTrue(
            all(spec.read_only is True for spec in self.registry.specs.values())
        )
        self.assertFalse(
            hasattr(self.registry, "register"),
        )

    def test_execute_many_runs_calls_sequentially_in_input_order(self):
        calls_seen = []

        def operations_result(db):
            calls_seen.append("operations")
            return valid_operations_response()

        def sla_result(db):
            calls_seen.append("sla")
            return valid_sla_risk_response()

        with (
            patch(
                "app.agents.tool_registry.operations_service."
                "get_operations_overview",
                side_effect=operations_result,
            ),
            patch(
                "app.agents.tool_registry.sla_risk_service.predict_sla_risk",
                side_effect=sla_result,
            ),
        ):
            results = self.registry.execute_many(
                (
                    ToolCall(ToolId.OPERATIONS_OVERVIEW, {}),
                    ToolCall(ToolId.SLA_RISK_PREDICTIONS, {}),
                ),
                self.db,
            )

        self.assertEqual(calls_seen, ["operations", "sla"])
        self.assertEqual(
            [result.tool_id for result in results],
            [ToolId.OPERATIONS_OVERVIEW, ToolId.SLA_RISK_PREDICTIONS],
        )

    def test_execute_many_returns_failure_and_remains_sequential(self):
        calls_seen = []

        def fail_operations(db):
            calls_seen.append("operations")
            raise RuntimeError("service failed")

        def should_not_run(db):
            calls_seen.append("sla")
            return valid_sla_risk_response()

        with (
            patch("app.agents.tool_registry.logger.exception"),
            patch(
                "app.agents.tool_registry.operations_service."
                "get_operations_overview",
                side_effect=fail_operations,
            ),
            patch(
                "app.agents.tool_registry.sla_risk_service.predict_sla_risk",
                side_effect=should_not_run,
            ),
        ):
            results = self.registry.execute_many(
                (
                    ToolCall(ToolId.OPERATIONS_OVERVIEW, {}),
                    ToolCall(ToolId.SLA_RISK_PREDICTIONS, {}),
                ),
                self.db,
            )

        self.assertEqual(calls_seen, ["operations", "sla"])
        self.assertEqual(
            [result.status for result in results],
            ["unavailable", "ok"],
        )


if __name__ == "__main__":
    unittest.main()
