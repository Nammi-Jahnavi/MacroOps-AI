import copy
import csv
import json
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path

from synthetic_data.generate_dataset import (
    AS_OF,
    CSV_COLUMNS,
    _label_for,
    generate_dataset,
    validate_dataset,
    write_dataset,
)


class SyntheticDatasetTests(unittest.TestCase):
    def test_generation_is_deterministic_for_fixed_seed(self):
        first = generate_dataset(seed=1234, order_count=200)
        second = generate_dataset(seed=1234, order_count=200)

        self.assertEqual(first, second)
        self.assertEqual(len(first["orders"]), 200)
        self.assertEqual(len(first["sla_labels"]), 200)

    def test_generated_relations_timestamps_labels_and_features_validate(self):
        dataset = generate_dataset(seed=5678, order_count=300)
        summary = validate_dataset(dataset, enforce_breach_range=False)

        self.assertEqual(
            summary["record_counts"]["deliveries"],
            summary["record_counts"]["orders"],
        )
        self.assertGreater(summary["sla_label_distribution"]["on_time"], 0)
        self.assertGreater(summary["sla_label_distribution"]["breached"], 0)
        self.assertTrue(
            all(
                _datetime(row["prediction_at"]) <= AS_OF
                for row in dataset["feature_snapshots"]
            )
        )
        self.assertNotIn(
            "delivered_at", CSV_COLUMNS["feature_snapshots"]
        )
        self.assertNotIn(
            "delivery_status", CSV_COLUMNS["feature_snapshots"]
        )
        self.assertNotIn(
            "target_sla_breach", CSV_COLUMNS["feature_snapshots"]
        )
        for label in dataset["sla_labels"]:
            if label["label_status"] == "CENSORED":
                self.assertIsNone(label["target_sla_breach"])

    def test_validation_rejects_unknown_order_delivery_and_partner_statuses(self):
        cases = (
            ("orders", "order_status"),
            ("deliveries", "delivery_status"),
            ("delivery_partners", "availability_status"),
        )
        for table, field in cases:
            with self.subTest(table=table, field=field):
                dataset = copy.deepcopy(
                    generate_dataset(seed=2345, order_count=20)
                )
                dataset[table][0][field] = "NOT_A_CANONICAL_STATUS"
                with self.assertRaisesRegex(ValueError, "status"):
                    validate_dataset(dataset, enforce_breach_range=False)

    def test_undelivered_label_depends_on_cutoff_and_promise(self):
        past_promise = AS_OF - timedelta(hours=1)
        future_promise = AS_OF + timedelta(hours=1)

        self.assertEqual(
            _label_for(None, past_promise),
            (
                "LABELED",
                1,
                "PROMISE_PASSED_UNDELIVERED_AT_CUTOFF",
            ),
        )
        self.assertEqual(
            _label_for(None, future_promise),
            (
                "CENSORED",
                None,
                "PROMISE_NOT_YET_DUE_AT_CUTOFF",
            ),
        )

    def test_writer_refuses_to_overwrite_and_exports_summary_counts(self):
        dataset = generate_dataset(seed=9012, order_count=150)
        with tempfile.TemporaryDirectory() as temporary_directory:
            output = Path(temporary_directory) / "dataset"
            result = write_dataset(dataset, output, seed=9012)

            with (result / "dataset_summary.json").open(
                encoding="utf-8"
            ) as handle:
                summary = json.load(handle)
            self.assertEqual(
                summary["record_counts"]["orders"],
                len(dataset["orders"]),
            )
            with (result / "orders.csv").open(
                encoding="utf-8-sig", newline=""
            ) as handle:
                self.assertEqual(
                    len(list(csv.DictReader(handle))),
                    len(dataset["orders"]),
                )
            with self.assertRaises(FileExistsError):
                write_dataset(dataset, output, seed=9012)


def _datetime(value):
    from datetime import datetime

    return datetime.fromisoformat(value.replace("Z", "+00:00"))


if __name__ == "__main__":
    unittest.main()
