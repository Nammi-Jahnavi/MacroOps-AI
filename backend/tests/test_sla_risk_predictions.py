import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np
from fastapi.testclient import TestClient
from app.main import app

from app.services.sla_risk_service import (
    EXPECTED_FEATURE_NAMES,
    SlaRiskModelArtifactError,
    extract_sla_risk_features,
    load_sla_risk_artifact,
    predict_sla_risk,
)


class FeatureExtractionTests(unittest.TestCase):
    def setUp(self):
        self.created = datetime(2026, 1, 5, 10, 30, tzinfo=timezone.utc)
        self.promised = datetime(2026, 1, 7, 10, 30, tzinfo=timezone.utc)
        self.pick_started = datetime(2026, 1, 5, 11, tzinfo=timezone.utc)
        self.pick_completed = datetime(2026, 1, 5, 13, tzinfo=timezone.utc)
        self.pack_started = datetime(2026, 1, 5, 13, 15, tzinfo=timezone.utc)
        self.pack_completed = datetime(2026, 1, 5, 15, 30, tzinfo=timezone.utc)
        self.items = [
            SimpleNamespace(quantity=2),
            SimpleNamespace(quantity=3),
        ]
        self.tasks = [
            SimpleNamespace(
                task_type="PICK",
                task_status="COMPLETED",
                started_at=self.pick_started,
                completed_at=self.pick_completed,
            ),
            SimpleNamespace(
                task_type="PACK",
                task_status="COMPLETED",
                started_at=self.pack_started,
                completed_at=self.pack_completed,
            ),
        ]

    def extract(self, **overrides):
        values = {
            "order_id": "00000000-0000-0000-0000-000000000001",
            "order_number": "ORD-001",
            "created_at": self.created,
            "promised_delivery_at": self.promised,
            "item_rows": self.items,
            "tasks": self.tasks,
        }
        values.update(overrides)
        return extract_sla_risk_features(**values)

    def test_feature_order_and_utc_prediction_values(self):
        candidate, reason = self.extract()

        self.assertIsNone(reason)
        self.assertEqual(len(EXPECTED_FEATURE_NAMES), 8)
        self.assertEqual(
            candidate.features,
            (
                5.0,
                48.0,
                2.0,
                5.0,
                120.0,
                135.0,
                15.0,
                0.0,
            ),
        )
        self.assertEqual(candidate.prediction_timestamp, self.pack_completed)

    def test_utc_hour_and_weekday_are_from_normalized_pack_completion(self):
        aware_plus_offset = datetime(
            2026,
            1,
            5,
            20,
            30,
            tzinfo=timezone(timedelta(hours=5, minutes=30)),
        )
        tasks = [
            SimpleNamespace(
                task_type="PICK",
                task_status="COMPLETED",
                started_at=self.pick_started,
                completed_at=self.pick_completed,
            ),
            SimpleNamespace(
                task_type="PACK",
                task_status="COMPLETED",
                started_at=self.pack_started,
                completed_at=aware_plus_offset,
            ),
        ]

        candidate, reason = extract_sla_risk_features(
            order_id="00000000-0000-0000-0000-000000000001",
            order_number="ORD-001",
            created_at=self.created,
            promised_delivery_at=self.promised,
            item_rows=self.items,
            tasks=tasks,
        )

        self.assertIsNone(reason)
        self.assertEqual(candidate.features[6], 15.0)
        self.assertEqual(candidate.features[7], 0.0)

    def test_missing_item_data_is_skipped(self):
        candidate, reason = self.extract(item_rows=[])
        self.assertIsNone(candidate)
        self.assertEqual(reason, "missing_item_data")

    def test_missing_pick_or_pack_task_is_skipped(self):
        candidate, reason = self.extract(tasks=[self.tasks[1]])
        self.assertIsNone(candidate)
        self.assertEqual(reason, "missing_pick_task")

        candidate, reason = self.extract(tasks=[self.tasks[0]])
        self.assertIsNone(candidate)
        self.assertEqual(reason, "missing_pack_task")

    def test_incomplete_tasks_are_skipped(self):
        incomplete = SimpleNamespace(
            task_type="PACK",
            task_status="COMPLETED",
            started_at=self.pack_started,
            completed_at=None,
        )
        candidate, reason = self.extract(tasks=[self.tasks[0], incomplete])
        self.assertIsNone(candidate)
        self.assertEqual(reason, "missing_pack_completed_at")

    def test_incomplete_task_status_is_skipped(self):
        incomplete_status = SimpleNamespace(
            task_type="PACK",
            task_status="IN_PROGRESS",
            started_at=self.pack_started,
            completed_at=self.pack_completed,
        )
        candidate, reason = self.extract(tasks=[self.tasks[0], incomplete_status])
        self.assertIsNone(candidate)
        self.assertEqual(reason, "incomplete_pack_task_status")

    def test_duplicate_tasks_are_rejected(self):
        candidate, reason = self.extract(tasks=[
            self.tasks[0],
            self.tasks[0],
            self.tasks[1],
        ])
        self.assertIsNone(candidate)
        self.assertEqual(reason, "duplicate_pick_task")

        candidate, reason = self.extract(tasks=[
            self.tasks[0],
            self.tasks[1],
            self.tasks[1],
        ])
        self.assertIsNone(candidate)
        self.assertEqual(reason, "duplicate_pack_task")

    def test_invalid_timestamps_and_durations_are_rejected(self):
        invalid_pick = SimpleNamespace(
            task_type="PICK",
            task_status="COMPLETED",
            started_at=self.pick_completed,
            completed_at=self.pick_started,
        )
        candidate, reason = self.extract(tasks=[invalid_pick, self.tasks[1]])
        self.assertIsNone(candidate)
        self.assertEqual(reason, "invalid_pick_duration")

        candidate, reason = self.extract(
            promised_delivery_at=self.created - timedelta(hours=1),
        )
        self.assertIsNone(candidate)
        self.assertEqual(reason, "invalid_promised_lead")


class ModelAndBatchTests(unittest.TestCase):
    class MockModel:
        def __init__(self, probabilities, predictions=None, classes=None):
            self.n_features_in_ = 8
            self.classes_ = np.asarray(classes or [0, 1])
            self.probabilities = probabilities
            self.predictions = predictions

        def predict(self, feature_matrix):
            if self.predictions is None:
                positive_index = list(self.classes_).index(1)
                return np.asarray([
                    1 if row[positive_index] >= 0.5
                    else 0
                    for row in np.asarray(self.probabilities)
                ])
            return np.asarray(self.predictions)

        def predict_proba(self, feature_matrix):
            return np.asarray(self.probabilities)

    def test_positive_class_probability_column_is_not_assumed(self):
        model = self.MockModel(
            probabilities=[[0.8, 0.2]],
            classes=[1, 0],
        )
        model.predict = Mock(side_effect=AssertionError("unused model output"))

        with patch(
            "app.services.sla_risk_service.load_sla_risk_artifact",
            return_value=model,
        ), patch(
            "app.services.sla_risk_service.retrieve_sla_risk_batches",
        ) as retrieve:
            retrieve.return_value = (
                [SimpleNamespace(
                    id="00000000-0000-0000-0000-000000000001",
                    order_number="ORD-001",
                    created_at=datetime(2026, 1, 5, tzinfo=timezone.utc),
                    promised_delivery_at=datetime(2026, 1, 6, tzinfo=timezone.utc),
                )],
                {
                    "00000000-0000-0000-0000-000000000001": [
                        SimpleNamespace(quantity=1)
                    ]
                },
                {
                    "00000000-0000-0000-0000-000000000001": [
                        SimpleNamespace(
                            task_type="PICK",
                            task_status="COMPLETED",
                            started_at=datetime(2026, 1, 5, 1, tzinfo=timezone.utc),
                            completed_at=datetime(2026, 1, 5, 2, tzinfo=timezone.utc),
                        ),
                        SimpleNamespace(
                            task_type="PACK",
                            task_status="COMPLETED",
                            started_at=datetime(2026, 1, 5, 2, tzinfo=timezone.utc),
                            completed_at=datetime(2026, 1, 5, 3, tzinfo=timezone.utc),
                        ),
                    ]
                },
            )

            result = predict_sla_risk(Mock())

        self.assertEqual(result["predictions"][0].breach_probability, 0.8)
        self.assertTrue(result["predictions"][0].predicted_breach)
        model.predict.assert_not_called()

    def test_invalid_probability_outputs_are_rejected(self):
        order_id = "00000000-0000-0000-0000-000000000001"
        order = SimpleNamespace(
            id=order_id,
            order_number="ORD-001",
            created_at=datetime(2026, 1, 5, tzinfo=timezone.utc),
            promised_delivery_at=datetime(2026, 1, 6, tzinfo=timezone.utc),
        )
        items = {order_id: [SimpleNamespace(quantity=1)]}
        tasks = {
            order_id: [
                SimpleNamespace(
                    task_type="PICK",
                    task_status="COMPLETED",
                    started_at=datetime(2026, 1, 5, 1, tzinfo=timezone.utc),
                    completed_at=datetime(2026, 1, 5, 2, tzinfo=timezone.utc),
                ),
                SimpleNamespace(
                    task_type="PACK",
                    task_status="COMPLETED",
                    started_at=datetime(2026, 1, 5, 2, tzinfo=timezone.utc),
                    completed_at=datetime(2026, 1, 5, 3, tzinfo=timezone.utc),
                ),
            ]
        }

        invalid_outputs = (
            [[0.2]],
            [[1.1, -0.1]],
            [[0.8, 0.8]],
            [[np.nan, 0.5]],
            [[0.2, 0.8], [0.4, 0.6]],
        )
        for probabilities in invalid_outputs:
            with self.subTest(probabilities=probabilities):
                model = self.MockModel(probabilities=probabilities)
                with patch(
                    "app.services.sla_risk_service.load_sla_risk_artifact",
                    return_value=model,
                ), patch(
                    "app.services.sla_risk_service.retrieve_sla_risk_batches",
                    return_value=([order], items, tasks),
                ), self.assertRaises(SlaRiskModelArtifactError):
                    predict_sla_risk(Mock())

    def test_artifact_accepts_reordered_binary_class_labels(self):
        import joblib

        model = self.MockModel(
            probabilities=[[0.2, 0.8]],
            classes=[1, 0],
        )
        with tempfile.TemporaryDirectory() as directory:
            artifact_path = Path(directory) / "reordered-classes.joblib"
            joblib.dump({
                "model": model,
                "feature_names": list(EXPECTED_FEATURE_NAMES),
                "target_name": "target_sla_breach",
                "prediction_point": "pack_completion",
                "synthetic_only": True,
            }, artifact_path)

            loaded_model = load_sla_risk_artifact(artifact_path)

            self.assertIsInstance(loaded_model, self.MockModel)
            self.assertEqual(loaded_model.classes_.tolist(), [1, 0])

    def test_threshold_is_inclusive_at_0_5(self):
        model = self.MockModel(
            probabilities=[[0.5, 0.5]],
        )

        with patch(
            "app.services.sla_risk_service.load_sla_risk_artifact",
            return_value=model,
        ), patch(
            "app.services.sla_risk_service.retrieve_sla_risk_batches",
        ) as retrieve:
            retrieve.return_value = (
                [SimpleNamespace(
                    id="00000000-0000-0000-0000-000000000001",
                    order_number="ORD-001",
                    created_at=datetime(2026, 1, 5, tzinfo=timezone.utc),
                    promised_delivery_at=datetime(2026, 1, 6, tzinfo=timezone.utc),
                )],
                {
                    "00000000-0000-0000-0000-000000000001": [
                        SimpleNamespace(quantity=1)
                    ]
                },
                {
                    "00000000-0000-0000-0000-000000000001": [
                        SimpleNamespace(
                            task_type="PICK",
                            task_status="COMPLETED",
                            started_at=datetime(2026, 1, 5, 1, tzinfo=timezone.utc),
                            completed_at=datetime(2026, 1, 5, 2, tzinfo=timezone.utc),
                        ),
                        SimpleNamespace(
                            task_type="PACK",
                            task_status="COMPLETED",
                            started_at=datetime(2026, 1, 5, 2, tzinfo=timezone.utc),
                            completed_at=datetime(2026, 1, 5, 3, tzinfo=timezone.utc),
                        ),
                    ]
                },
            )

            result = predict_sla_risk(Mock())

        self.assertTrue(result["predictions"][0].predicted_breach)

    def test_empty_prediction_batch_returns_zero_counts(self):
        model = self.MockModel(probabilities=[])
        model.predict = Mock(side_effect=AssertionError("predict should not run"))
        model.predict_proba = Mock(side_effect=AssertionError("predict_proba should not run"))

        with patch(
            "app.services.sla_risk_service.load_sla_risk_artifact",
            return_value=model,
        ), patch(
            "app.services.sla_risk_service.retrieve_sla_risk_batches",
            return_value=([], {}, {}),
        ):
            result = predict_sla_risk(Mock())

        self.assertEqual(result["total_orders_examined"], 0)
        self.assertEqual(result["scored"], 0)
        self.assertEqual(result["skipped"], 0)
        self.assertEqual(result["predictions"], [])

    def test_invalid_order_does_not_block_valid_prediction(self):
        model = self.MockModel(probabilities=[[0.2, 0.8]])
        invalid_order = SimpleNamespace(
            id="00000000-0000-0000-0000-000000000002",
            order_number="BAD",
            created_at=datetime(2026, 1, 5, tzinfo=timezone.utc),
            promised_delivery_at=datetime(2026, 1, 6, tzinfo=timezone.utc),
        )
        valid_order = SimpleNamespace(
            id="00000000-0000-0000-0000-000000000001",
            order_number="GOOD",
            created_at=datetime(2026, 1, 5, tzinfo=timezone.utc),
            promised_delivery_at=datetime(2026, 1, 6, tzinfo=timezone.utc),
        )

        with patch(
            "app.services.sla_risk_service.load_sla_risk_artifact",
            return_value=model,
        ), patch(
            "app.services.sla_risk_service.retrieve_sla_risk_batches",
        ) as retrieve:
            retrieve.return_value = (
                [invalid_order, valid_order],
                {
                    valid_order.id: [SimpleNamespace(quantity=1)]
                },
                {
                    valid_order.id: [
                        SimpleNamespace(
                            task_type="PICK",
                            task_status="COMPLETED",
                            started_at=datetime(2026, 1, 5, 1, tzinfo=timezone.utc),
                            completed_at=datetime(2026, 1, 5, 2, tzinfo=timezone.utc),
                        ),
                        SimpleNamespace(
                            task_type="PACK",
                            task_status="COMPLETED",
                            started_at=datetime(2026, 1, 5, 2, tzinfo=timezone.utc),
                            completed_at=datetime(2026, 1, 5, 3, tzinfo=timezone.utc),
                        ),
                    ]
                },
            )

            result = predict_sla_risk(Mock())

        self.assertEqual(result["scored"], 1)
        self.assertEqual(result["skipped"], 1)
        self.assertEqual(result["skipped_reason_counts"], {"missing_item_data": 1})

    def test_missing_artifact_is_reported(self):
        with tempfile.TemporaryDirectory() as directory:
            missing = Path(directory) / "missing.joblib"
            with self.assertRaises(SlaRiskModelArtifactError):
                load_sla_risk_artifact(missing)

    def test_incompatible_artifact_is_reported(self):
        import joblib
        with tempfile.TemporaryDirectory() as directory:
            artifact_path = Path(directory) / "incompatible.joblib"
            joblib.dump({
                "model": self.MockModel([[0.2, 0.8]]),
                "feature_names": ["wrong"],
                "target_name": "target_sla_breach",
                "prediction_point": "pack_completion",
                "synthetic_only": True,
            }, artifact_path)
            with self.assertRaises(SlaRiskModelArtifactError):
                load_sla_risk_artifact(artifact_path)

    def test_route_returns_503_for_model_artifact_error(self):
        with patch(
            "app.api.routes.sla.predict_sla_risk",
            side_effect=SlaRiskModelArtifactError("incompatible"),
        ):
            response = TestClient(app).get("/api/sla/risk-predictions")

        self.assertEqual(response.status_code, 503)
        self.assertEqual(
            response.json()["detail"],
            "SLA risk model is unavailable.",
        )


if __name__ == "__main__":
    unittest.main()
