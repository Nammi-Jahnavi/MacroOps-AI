import unittest
from pathlib import Path

from ml.train_sla_risk import (
    DEFAULT_DATA_DIR,
    EXPECTED_BREACHED,
    EXPECTED_ON_TIME,
    EXPECTED_ROWS,
    INITIAL_FEATURES,
    chronological_split,
    load_training_data,
)


class SlaRiskTrainingDataTests(unittest.TestCase):
    def test_loader_joins_and_filters_expected_labeled_rows(self):
        data = load_training_data(DEFAULT_DATA_DIR)

        self.assertEqual(len(data.target), EXPECTED_ROWS)
        self.assertEqual(len(data.features), EXPECTED_ROWS)
        self.assertEqual(data.feature_names, INITIAL_FEATURES)
        self.assertEqual(
            int((data.target == 0).sum()),
            EXPECTED_ON_TIME,
        )
        self.assertEqual(
            int((data.target == 1).sum()),
            EXPECTED_BREACHED,
        )

    def test_chronological_split_uses_70_15_15_boundaries(self):
        split = chronological_split(EXPECTED_ROWS)

        self.assertEqual(split["train"], (0, 3469))
        self.assertEqual(split["validation"], (3469, 4213))
        self.assertEqual(split["test"], (4213, 4957))

    def test_model_feature_list_is_exactly_the_approved_eight(self):
        self.assertEqual(
            INITIAL_FEATURES,
            (
                "simulated_order_age_hours",
                "simulated_promised_lead_hours",
                "simulated_item_count",
                "simulated_total_units",
                "simulated_pick_duration_minutes",
                "simulated_pack_duration_minutes",
                "simulated_hour_of_day",
                "simulated_weekday",
            ),
        )

    def test_training_data_is_sorted_by_prediction_time(self):
        data = load_training_data(Path(DEFAULT_DATA_DIR))

        self.assertEqual(
            data.prediction_times,
            tuple(sorted(data.prediction_times)),
        )


if __name__ == "__main__":
    unittest.main()
