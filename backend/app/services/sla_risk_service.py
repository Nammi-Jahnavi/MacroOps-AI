from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable
from uuid import UUID

import joblib
import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.order import Order
from app.models.order_item import OrderItem
from app.models.pick_pack_task import PickPackTask


MODEL_IDENTIFIER = "synthetic_sla_risk_v1"
PREDICTION_POINT = "pack_completion"
THRESHOLD = 0.5
EXPECTED_FEATURE_NAMES = (
    "simulated_order_age_hours",
    "simulated_promised_lead_hours",
    "simulated_item_count",
    "simulated_total_units",
    "simulated_pick_duration_minutes",
    "simulated_pack_duration_minutes",
    "simulated_hour_of_day",
    "simulated_weekday",
)


class SlaRiskModelArtifactError(RuntimeError):
    pass


@dataclass(frozen=True)
class SlaRiskCandidate:
    order_id: UUID
    order_number: str
    prediction_timestamp: datetime
    features: tuple[float, float, float, float, float, float, float, float]


@dataclass(frozen=True)
class SlaRiskPrediction:
    order_id: UUID
    order_number: str
    predicted_breach: bool
    breach_probability: float
    prediction_timestamp: datetime


def normalize_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def extract_sla_risk_features(
    *,
    order_id: UUID,
    order_number: str,
    created_at: datetime | None,
    promised_delivery_at: datetime | None,
    item_rows: Iterable[Any],
    tasks: Iterable[PickPackTask],
) -> tuple[SlaRiskCandidate | None, str | None]:
    if created_at is None:
        return None, "missing_order_created_at"
    if promised_delivery_at is None:
        return None, "missing_promised_delivery_at"

    created_at = normalize_utc(created_at)
    promised_at = normalize_utc(promised_delivery_at)

    items = list(item_rows)
    if not items:
        return None, "missing_item_data"

    item_count = len(items)
    quantities = []
    for item in items:
        quantity = getattr(item, "quantity", None)
        if isinstance(quantity, (float, np.floating)):
            quantity = float(quantity)
        if quantity is None or isinstance(quantity, bool):
            return None, "missing_or_invalid_item_quantity"
        try:
            quantity_value = float(quantity)
        except (TypeError, ValueError):
            return None, "missing_or_invalid_item_quantity"
        if not math.isfinite(quantity_value) or quantity_value <= 0:
            return None, "missing_or_invalid_item_quantity"
        quantities.append(quantity_value)

    task_list = list(tasks)
    pick_tasks = [
        task for task in task_list
        if (task.task_type or "").upper() == "PICK"
    ]
    pack_tasks = [
        task for task in task_list
        if (task.task_type or "").upper() == "PACK"
    ]

    if len(pick_tasks) == 0:
        return None, "missing_pick_task"
    if len(pick_tasks) > 1:
        return None, "duplicate_pick_task"
    if len(pack_tasks) == 0:
        return None, "missing_pack_task"
    if len(pack_tasks) > 1:
        return None, "duplicate_pack_task"

    pick = pick_tasks[0]
    pack = pack_tasks[0]

    if (pick.task_status or "").upper() != "COMPLETED":
        return None, "incomplete_pick_task_status"
    if (pack.task_status or "").upper() != "COMPLETED":
        return None, "incomplete_pack_task_status"
    if pick.started_at is None:
        return None, "missing_pick_started_at"
    if pick.completed_at is None:
        return None, "missing_pick_completed_at"
    if pack.started_at is None:
        return None, "missing_pack_started_at"
    if pack.completed_at is None:
        return None, "missing_pack_completed_at"

    pick_started = normalize_utc(pick.started_at)
    pick_completed = normalize_utc(pick.completed_at)
    pack_started = normalize_utc(pack.started_at)
    pack_completed = normalize_utc(pack.completed_at)

    if pick_completed < pick_started:
        return None, "invalid_pick_duration"
    if pack_completed < pack_started:
        return None, "invalid_pack_duration"
    if promised_at < created_at:
        return None, "invalid_promised_lead"
    if pack_completed < created_at:
        return None, "invalid_order_age"

    order_age_hours = (pack_completed - created_at).total_seconds() / 3600
    promised_lead_hours = (promised_at - created_at).total_seconds() / 3600
    pick_duration_minutes = (
        pick_completed - pick_started
    ).total_seconds() / 60
    pack_duration_minutes = (
        pack_completed - pack_started
    ).total_seconds() / 60
    total_units = sum(quantities)

    feature_values = (
        order_age_hours,
        promised_lead_hours,
        float(item_count),
        float(total_units),
        pick_duration_minutes,
        pack_duration_minutes,
        float(pack_completed.hour),
        float(pack_completed.weekday()),
    )

    if not all(math.isfinite(value) for value in feature_values):
        return None, "non_finite_feature_value"

    return SlaRiskCandidate(
        order_id=order_id,
        order_number=order_number,
        prediction_timestamp=pack_completed,
        features=feature_values,
    ), None


def load_sla_risk_artifact(
    artifact_path: str | Path | None = None,
) -> Any:
    if artifact_path is None:
        backend_root = Path(__file__).resolve().parents[2]
        artifact_path = (
            backend_root
            / "ml"
            / "experiments"
            / "sla_risk_synthetic_v1_seed_20261210"
            / "selected_model.joblib"
        )
    else:
        artifact_path = Path(artifact_path)

    try:
        artifact = joblib.load(artifact_path)
    except FileNotFoundError as error:
        raise SlaRiskModelArtifactError(
            "SLA risk model artifact is missing."
        ) from error
    except Exception as error:
        raise SlaRiskModelArtifactError(
            "SLA risk model artifact could not be loaded."
        ) from error

    if not isinstance(artifact, dict):
        raise SlaRiskModelArtifactError(
            "SLA risk model artifact metadata is invalid."
        )

    model = artifact.get("model")
    if model is None:
        raise SlaRiskModelArtifactError(
            "SLA risk model artifact does not contain a model."
        )

    feature_names = artifact.get("feature_names")
    if (
        not isinstance(feature_names, (list, tuple))
        or tuple(feature_names) != EXPECTED_FEATURE_NAMES
    ):
        raise SlaRiskModelArtifactError(
            "SLA risk model feature names or order are incompatible."
        )
    if artifact.get("target_name") != "target_sla_breach":
        raise SlaRiskModelArtifactError(
            "SLA risk model target metadata is incompatible."
        )
    if artifact.get("prediction_point") != PREDICTION_POINT:
        raise SlaRiskModelArtifactError(
            "SLA risk model prediction point is incompatible."
        )
    if artifact.get("synthetic_only") is not True:
        raise SlaRiskModelArtifactError(
            "SLA risk model synthetic-only metadata is missing."
        )

    n_features = getattr(model, "n_features_in_", None)
    if n_features != len(EXPECTED_FEATURE_NAMES):
        raise SlaRiskModelArtifactError(
            "SLA risk model input shape is incompatible."
        )

    classes = getattr(model, "classes_", None)
    if classes is None:
        raise SlaRiskModelArtifactError(
            "SLA risk model class labels are unavailable."
        )
    class_values = tuple(np.asarray(classes).tolist())
    if np.asarray(classes).ndim != 1 or class_values not in ((0, 1), (1, 0)):
        raise SlaRiskModelArtifactError(
            "SLA risk model class labels are incompatible."
        )

    if not callable(getattr(model, "predict_proba", None)):
        raise SlaRiskModelArtifactError(
            "SLA risk model does not support probabilities."
        )

    return model


def retrieve_sla_risk_batches(db: Session) -> tuple[
    list[Order],
    dict[UUID, list[OrderItem]],
    dict[UUID, list[PickPackTask]],
]:
    orders = db.execute(
        select(Order).order_by(Order.promised_delivery_at.asc())
    ).scalars().all()

    item_rows = db.execute(
        select(OrderItem.order_id, OrderItem.quantity)
    ).all()
    items_by_order: dict[UUID, list[OrderItem]] = {}
    for row in item_rows:
        order_id = row.order_id
        items_by_order.setdefault(order_id, []).append(row)

    tasks = db.execute(
        select(PickPackTask).order_by(PickPackTask.created_at.asc())
    ).scalars().all()
    tasks_by_order: dict[UUID, list[PickPackTask]] = {}
    for task in tasks:
        tasks_by_order.setdefault(task.order_id, []).append(task)

    return list(orders), items_by_order, tasks_by_order


def _class_one_probability(
    model: Any,
    probability_rows: Any,
    expected_rows: int,
) -> tuple[list[float], int]:
    try:
        probabilities = np.asarray(probability_rows, dtype=np.float64)
        classes = np.asarray(model.classes_)
    except (TypeError, ValueError, AttributeError) as error:
        raise SlaRiskModelArtifactError(
            "SLA risk model returned invalid probabilities or class labels."
        ) from error

    if (
        classes.ndim != 1
        or tuple(classes.tolist()) not in ((0, 1), (1, 0))
    ):
        raise SlaRiskModelArtifactError(
            "SLA risk model class labels are incompatible."
        )
    if probabilities.shape != (expected_rows, len(classes)):
        raise SlaRiskModelArtifactError(
            "SLA risk model returned invalid probability shape."
        )

    matches = np.flatnonzero(classes == 1)
    if len(matches) != 1:
        raise SlaRiskModelArtifactError(
            "SLA risk model does not have a unique positive class."
        )
    class_index = int(matches[0])
    if not all(
        math.isfinite(float(value)) and 0.0 <= float(value) <= 1.0
        for value in probabilities.flat
    ):
        raise SlaRiskModelArtifactError(
            "SLA risk model returned invalid probabilities."
        )
    if not np.allclose(
        probabilities.sum(axis=1),
        1.0,
        rtol=0.0,
        atol=1e-6,
    ):
        raise SlaRiskModelArtifactError(
            "SLA risk model returned probabilities that do not sum to one."
        )

    positive_probabilities = probabilities[:, class_index].tolist()
    return [float(value) for value in positive_probabilities], class_index


def predict_sla_risk(db: Session) -> dict[str, Any]:
    model = load_sla_risk_artifact()
    orders, items_by_order, tasks_by_order = retrieve_sla_risk_batches(db)

    candidates: list[SlaRiskCandidate] = []
    skipped_reason_counts: Counter[str] = Counter()

    for order in orders:
        item_rows = items_by_order.get(order.id, [])
        tasks = tasks_by_order.get(order.id, [])
        candidate, reason = extract_sla_risk_features(
            order_id=order.id,
            order_number=order.order_number,
            created_at=order.created_at,
            promised_delivery_at=order.promised_delivery_at,
            item_rows=item_rows,
            tasks=tasks,
        )
        if reason is not None:
            skipped_reason_counts[reason] += 1
        elif candidate is not None:
            candidates.append(candidate)

    predictions: list[SlaRiskPrediction] = []

    if candidates:
        feature_matrix = np.asarray(
            [candidate.features for candidate in candidates],
            dtype=np.float64,
        )
        if feature_matrix.shape != (len(candidates), len(EXPECTED_FEATURE_NAMES)):
            raise SlaRiskModelArtifactError(
                "SLA risk model input shape is incompatible."
            )

        try:
            probability_rows = model.predict_proba(feature_matrix)
        except Exception as error:
            raise SlaRiskModelArtifactError(
                "SLA risk model inference failed."
            ) from error

        positive_probabilities, _ = _class_one_probability(
            model,
            probability_rows,
            len(candidates),
        )

        for candidate, probability in zip(candidates, positive_probabilities):
            predictions.append(SlaRiskPrediction(
                order_id=candidate.order_id,
                order_number=candidate.order_number,
                predicted_breach=probability >= THRESHOLD,
                breach_probability=probability,
                prediction_timestamp=candidate.prediction_timestamp,
            ))

    return {
        "model_identifier": MODEL_IDENTIFIER,
        "prediction_point": PREDICTION_POINT,
        "threshold": THRESHOLD,
        "total_orders_examined": len(orders),
        "scored": len(predictions),
        "skipped": len(orders) - len(predictions),
        "skipped_reason_counts": dict(sorted(skipped_reason_counts.items())),
        "predictions": predictions,
        "experimental_notice": (
            "Experimental SLA risk model trained on synthetic data only; "
            "probabilities are not calibrated production estimates."
        ),
    }
