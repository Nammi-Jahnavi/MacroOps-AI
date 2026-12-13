from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import shutil
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import sklearn
from sklearn.ensemble import GradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    accuracy_score,
    average_precision_score,
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
)
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.utils.class_weight import compute_sample_weight


SEED = 20261210
EXPECTED_SNAPSHOTS = 4_990
EXPECTED_LABELS = 5_000
EXPECTED_ROWS = 4_957
EXPECTED_ON_TIME = 3_599
EXPECTED_BREACHED = 1_358
DECISION_THRESHOLD = 0.5

BACKEND_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATA_DIR = (
    BACKEND_ROOT
    / "generated"
    / "synthetic_operational_v1_seed_20261210"
)
DEFAULT_OUTPUT_DIR = (
    Path(__file__).resolve().parent
    / "experiments"
    / "sla_risk_synthetic_v1_seed_20261210"
)

INITIAL_FEATURES = (
    "simulated_order_age_hours",
    "simulated_promised_lead_hours",
    "simulated_item_count",
    "simulated_total_units",
    "simulated_pick_duration_minutes",
    "simulated_pack_duration_minutes",
    "simulated_hour_of_day",
    "simulated_weekday",
)

FORBIDDEN_MODEL_COLUMNS = {
    "order_id",
    "warehouse_id",
    "prediction_at",
    "simulated_candidate_partner_id",
    "simulated_partner_availability",
    "simulated_estimated_distance_km",
    "simulated_inventory_available_units",
    "simulated_inventory_reserved_units",
    "simulated_inventory_stockout_products",
    "simulated_warehouse_open_orders",
    "delivered_at",
    "delivery_status",
    "delivery_status_at_cutoff",
    "target_sla_breach",
    "label_status",
    "label_reason",
    "resolved_at",
    "exception_status",
}


@dataclass(frozen=True)
class TrainingData:
    features: np.ndarray
    target: np.ndarray
    order_ids: tuple[str, ...]
    prediction_times: tuple[datetime, ...]
    feature_names: tuple[str, ...]
    source_hashes: dict[str, str]


def _read_csv(path: Path) -> tuple[list[dict[str, str]], tuple[str, ...]]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None:
            raise ValueError(f"CSV has no header: {path}")
        return list(reader), tuple(reader.fieldnames)


def _parse_utc(value: str, field: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"Invalid {field} timestamp: {value!r}") from exc
    if parsed.tzinfo is None:
        raise ValueError(f"{field} timestamp must include a timezone")
    return parsed.astimezone(timezone.utc)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_training_data(data_dir: Path = DEFAULT_DATA_DIR) -> TrainingData:
    data_dir = data_dir.resolve()
    features_path = data_dir / "feature_snapshots.csv"
    labels_path = data_dir / "sla_labels.csv"
    summary_path = data_dir / "dataset_summary.json"
    for path in (features_path, labels_path, summary_path):
        if not path.is_file():
            raise FileNotFoundError(f"Required experiment input is missing: {path}")

    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    if summary.get("synthetic_only") is not True:
        raise ValueError("This experiment expects the audited synthetic dataset")
    if summary.get("model_training_performed") is not False:
        raise ValueError("Dataset summary indicates a prior training run")
    summary_counts = summary.get("record_counts", {})
    if (
        summary_counts.get("feature_snapshots") != EXPECTED_SNAPSHOTS
        or summary_counts.get("sla_labels") != EXPECTED_LABELS
    ):
        raise ValueError("Dataset summary row counts differ from the audited input")

    feature_rows, feature_columns = _read_csv(features_path)
    label_rows, label_columns = _read_csv(labels_path)
    if len(feature_rows) != EXPECTED_SNAPSHOTS:
        raise ValueError(
            f"Expected {EXPECTED_SNAPSHOTS} feature snapshots, got {len(feature_rows)}"
        )
    if len(label_rows) != EXPECTED_LABELS:
        raise ValueError(
            f"Expected {EXPECTED_LABELS} SLA labels, got {len(label_rows)}"
        )
    missing_features = set(INITIAL_FEATURES) - set(feature_columns)
    if missing_features:
        raise ValueError(
            "Missing required model feature columns: "
            + ", ".join(sorted(missing_features))
        )
    if "order_id" not in feature_columns or "prediction_at" not in feature_columns:
        raise ValueError("Feature CSV must contain order_id and prediction_at")
    required_label_columns = {
        "order_id", "label_status", "target_sla_breach",
    }
    if not required_label_columns.issubset(label_columns):
        raise ValueError(
            "SLA label CSV is missing required columns: "
            + ", ".join(sorted(required_label_columns - set(label_columns)))
        )
    if set(INITIAL_FEATURES) & FORBIDDEN_MODEL_COLUMNS:
        raise ValueError("Approved feature list includes a forbidden model column")

    feature_by_order: dict[str, dict[str, str]] = {}
    for row in feature_rows:
        order_id = row["order_id"]
        if not order_id or order_id in feature_by_order:
            raise ValueError("Feature snapshots contain a missing or duplicate order_id")
        feature_by_order[order_id] = row
    label_by_order: dict[str, dict[str, str]] = {}
    for row in label_rows:
        order_id = row["order_id"]
        if not order_id or order_id in label_by_order:
            raise ValueError("SLA labels contain a missing or duplicate order_id")
        label_by_order[order_id] = row

    if len(feature_by_order) != len(feature_rows):
        raise ValueError("Feature snapshot order IDs are not unique")
    if len(label_by_order) != len(label_rows):
        raise ValueError("SLA label order IDs are not unique")
    missing_labels = set(feature_by_order) - set(label_by_order)
    if missing_labels:
        raise ValueError(
            f"{len(missing_labels)} feature snapshots have no matching SLA label"
        )
    orders_without_snapshots = set(label_by_order) - set(feature_by_order)
    if len(orders_without_snapshots) != EXPECTED_LABELS - EXPECTED_SNAPSHOTS:
        raise ValueError(
            "Unexpected number of labeled orders without feature snapshots"
        )
    if any(
        label_by_order[order_id]["label_status"] != "CENSORED"
        or label_by_order[order_id]["target_sla_breach"]
        for order_id in orders_without_snapshots
    ):
        raise ValueError(
            "Orders without snapshots must be censored and unlabeled"
        )
    for order_id, label in label_by_order.items():
        raw_target = label["target_sla_breach"]
        if label["label_status"] == "CENSORED":
            if raw_target:
                raise ValueError("Censored records must not have a target label")
        elif label["label_status"] == "LABELED":
            if raw_target not in {"0", "1"}:
                raise ValueError(
                    f"Labeled record has invalid target for order_id {order_id}"
                )
        else:
            raise ValueError(
                f"Unknown label status for order_id {order_id}"
            )

    eligible: list[tuple[datetime, str, list[float], int]] = []
    as_of = _parse_utc(summary["as_of_utc"], "as_of_utc")
    for order_id, feature_row in feature_by_order.items():
        label = label_by_order[order_id]
        label_status = label["label_status"]
        raw_target = label["target_sla_breach"]
        prediction_at = _parse_utc(
            feature_row["prediction_at"], "prediction_at"
        )
        if prediction_at > as_of:
            raise ValueError(
                f"Prediction time exceeds dataset cutoff for order_id {order_id}"
            )
        if label_status == "CENSORED":
            continue
        if label_status != "LABELED" or raw_target not in {"0", "1"}:
            raise ValueError(
                f"Invalid label status/target for order_id {order_id}"
            )

        values = []
        for feature_name in INITIAL_FEATURES:
            raw_value = feature_row[feature_name]
            if raw_value == "":
                raise ValueError(
                    f"Missing {feature_name} for order_id {order_id}"
                )
            try:
                value = float(raw_value)
            except ValueError as exc:
                raise ValueError(
                    f"Non-numeric {feature_name} for order_id {order_id}"
                ) from exc
            if not np.isfinite(value):
                raise ValueError(
                    f"Non-finite {feature_name} for order_id {order_id}"
                )
            values.append(value)
        eligible.append((prediction_at, order_id, values, int(raw_target)))

    eligible.sort(key=lambda row: (row[0], row[1]))
    if len(eligible) != EXPECTED_ROWS:
        raise ValueError(
            f"Expected {EXPECTED_ROWS} labeled joined rows, got {len(eligible)}"
        )

    target = np.asarray([row[3] for row in eligible], dtype=np.int64)
    target_counts = np.bincount(target, minlength=2)
    if (
        int(target_counts[0]) != EXPECTED_ON_TIME
        or int(target_counts[1]) != EXPECTED_BREACHED
    ):
        raise ValueError(
            "Unexpected target distribution: "
            f"on_time={int(target_counts[0])}, "
            f"breached={int(target_counts[1])}"
        )

    return TrainingData(
        features=np.asarray([row[2] for row in eligible], dtype=np.float64),
        target=target,
        order_ids=tuple(row[1] for row in eligible),
        prediction_times=tuple(row[0] for row in eligible),
        feature_names=INITIAL_FEATURES,
        source_hashes={
            "feature_snapshots.csv": _sha256(features_path),
            "sla_labels.csv": _sha256(labels_path),
        },
    )


def chronological_split(row_count: int) -> dict[str, tuple[int, int]]:
    if row_count < 3:
        raise ValueError("At least three labeled examples are required")
    train_end = int(row_count * 0.70)
    validation_end = int(row_count * 0.85)
    if train_end == 0 or validation_end <= train_end or validation_end >= row_count:
        raise ValueError("Chronological split produced an empty partition")
    return {
        "train": (0, train_end),
        "validation": (train_end, validation_end),
        "test": (validation_end, row_count),
    }


def _make_model(model_name: str, seed: int) -> Any:
    if model_name == "logistic_regression":
        return Pipeline([
            ("scaler", StandardScaler()),
            ("classifier", LogisticRegression(
                class_weight="balanced",
                max_iter=2_000,
                random_state=seed,
            )),
        ])
    if model_name == "gradient_boosted_tree":
        return GradientBoostingClassifier(
            learning_rate=0.05,
            max_depth=2,
            n_estimators=100,
            random_state=seed,
        )
    raise ValueError(f"Unsupported model: {model_name}")


def _fit_model(model_name: str, model: Any, x: np.ndarray, y: np.ndarray) -> Any:
    if model_name == "gradient_boosted_tree":
        weights = compute_sample_weight(class_weight="balanced", y=y)
        model.fit(x, y, sample_weight=weights)
    else:
        model.fit(x, y)
    return model


def _metrics(model: Any, x: np.ndarray, y: np.ndarray) -> dict[str, Any]:
    probabilities = model.predict_proba(x)[:, 1]
    predictions = (probabilities >= DECISION_THRESHOLD).astype(np.int64)
    matrix = confusion_matrix(y, predictions, labels=[0, 1])
    return {
        "precision": float(precision_score(y, predictions, zero_division=0)),
        "recall": float(recall_score(y, predictions, zero_division=0)),
        "f1": float(f1_score(y, predictions, zero_division=0)),
        "accuracy": float(accuracy_score(y, predictions)),
        "roc_auc": float(roc_auc_score(y, probabilities)),
        "average_precision": float(average_precision_score(y, probabilities)),
        "confusion_matrix_labels_0_1": matrix.tolist(),
        "decision_threshold": DECISION_THRESHOLD,
    }


def _class_counts(target: np.ndarray) -> dict[str, int]:
    counts = np.bincount(target, minlength=2)
    return {"on_time": int(counts[0]), "breached": int(counts[1])}


def train_experiment(
    data: TrainingData,
    seed: int = SEED,
) -> tuple[dict[str, Any], Any]:
    split = chronological_split(len(data.target))
    train_start, train_end = split["train"]
    validation_start, validation_end = split["validation"]
    test_start, test_end = split["test"]

    if not (
        data.prediction_times[train_start]
        <= data.prediction_times[train_end - 1]
        <= data.prediction_times[validation_start]
        <= data.prediction_times[validation_end - 1]
        <= data.prediction_times[test_start]
        <= data.prediction_times[test_end - 1]
    ):
        raise ValueError("Training data is not sorted chronologically")

    x_train = data.features[train_start:train_end]
    y_train = data.target[train_start:train_end]
    x_validation = data.features[validation_start:validation_end]
    y_validation = data.target[validation_start:validation_end]
    x_test = data.features[test_start:test_end]
    y_test = data.target[test_start:test_end]

    validation_results = {}
    for model_name in ("logistic_regression", "gradient_boosted_tree"):
        model = _fit_model(
            model_name,
            _make_model(model_name, seed),
            x_train,
            y_train,
        )
        validation_results[model_name] = _metrics(
            model, x_validation, y_validation
        )

    selected_name = max(
        ("logistic_regression", "gradient_boosted_tree"),
        key=lambda name: (
            validation_results[name]["f1"],
            name == "logistic_regression",
        ),
    )
    selected_model = _fit_model(
        selected_name,
        _make_model(selected_name, seed),
        data.features[:validation_end],
        data.target[:validation_end],
    )
    test_results = _metrics(selected_model, x_test, y_test)

    report = {
        "experiment_name": "synthetic_sla_risk_v1",
        "dataset": "synthetic_operational_v1_seed_20261210",
        "synthetic_only": True,
        "prediction_point": "pack_completion",
        "seed": seed,
        "scikit_learn_version": sklearn.__version__,
        "feature_names": list(data.feature_names),
        "feature_count": len(data.feature_names),
        "excluded_model_columns": sorted(FORBIDDEN_MODEL_COLUMNS),
        "model_configurations": {
            "logistic_regression": {
                "scaling": "StandardScaler",
                "class_weight": "balanced",
                "max_iter": 2000,
            },
            "gradient_boosted_tree": {
                "estimator": "GradientBoostingClassifier",
                "learning_rate": 0.05,
                "max_depth": 2,
                "n_estimators": 100,
                "sample_weight": "balanced",
            },
        },
        "threshold_policy": (
            "Fixed at 0.5; no threshold tuning was performed."
        ),
        "model_selection": {
            "criterion": "validation F1 at fixed threshold 0.5",
            "test_set_used_for_selection": False,
            "selected_model": selected_name,
            "validation_metrics": validation_results,
        },
        "test_evaluation": {
            "evaluated_model": selected_name,
            "metrics": test_results,
        },
        "rows": {
            "total_labeled_joined": len(data.target),
            "train": train_end - train_start,
            "validation": validation_end - validation_start,
            "test": test_end - test_start,
            "train_target_distribution": _class_counts(y_train),
            "validation_target_distribution": _class_counts(y_validation),
            "test_target_distribution": _class_counts(y_test),
            "final_fit_rows_train_plus_validation": validation_end,
        },
        "chronological_ranges": {
            name: {
                "first_prediction_at": data.prediction_times[start].isoformat(),
                "last_prediction_at": data.prediction_times[end - 1].isoformat(),
            }
            for name, (start, end) in split.items()
        },
        "source_sha256": data.source_hashes,
        "notes": [
            "Only the eight explicitly listed initial features were supplied to the models.",
            "Validation F1 selected the model; the test set was used once for final evaluation.",
            "The selected model was refit on train plus validation before test evaluation.",
            "Metrics describe a synthetic experiment and are not production evidence.",
        ],
    }
    return report, selected_model


def write_experiment(
    report: dict[str, Any],
    model: Any,
    output_dir: Path,
    data_dir: Path = DEFAULT_DATA_DIR,
) -> Path:
    destination = output_dir.resolve()
    source = data_dir.resolve()
    if destination == source or source in destination.parents:
        raise ValueError("Experiment output must be outside the input dataset")
    if destination.exists():
        raise FileExistsError(
            f"Refusing to overwrite existing experiment output: {destination}"
        )
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = Path(tempfile.mkdtemp(
        prefix=".sla-risk-experiment-",
        dir=destination.parent,
    ))
    try:
        artifact_name = "selected_model.joblib"
        report["output_dir"] = str(destination)
        joblib.dump({
            "model": model,
            "feature_names": list(INITIAL_FEATURES),
            "target_name": "target_sla_breach",
            "prediction_point": "pack_completion",
            "synthetic_only": True,
        }, temporary_path / artifact_name)
        report["model_artifact"] = artifact_name
        with (temporary_path / "experiment_report.json").open(
            "w", encoding="utf-8"
        ) as handle:
            json.dump(report, handle, indent=2, sort_keys=True)
            handle.write("\n")
        os.rename(temporary_path, destination)
    except Exception:
        if temporary_path.exists():
            shutil.rmtree(temporary_path)
        raise
    return destination


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Run the first synthetic-only SLA risk experiment using "
            "chronological train/validation/test splits."
        )
    )
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--seed", type=int, default=SEED)
    return parser.parse_args()


def main() -> None:
    args = _parse_args()
    data = load_training_data(args.data_dir)
    report, model = train_experiment(data, seed=args.seed)
    write_experiment(
        report, model, args.output_dir, data_dir=args.data_dir
    )
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
