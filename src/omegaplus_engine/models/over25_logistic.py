"""Governed five-feature logistic specialist for Over 2.5 research candidates.

The estimator is dependency-free, fitted only on an explicitly approved chronological
training partition, and returns no evaluation, forecasting, or production permission.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import math
import re
from typing import Mapping, Sequence

from omegaplus_engine.data.source_registry import DataSource, require_source_permission

FEATURES = (
    "home_goals_for_avg",
    "home_goals_against_avg",
    "away_goals_for_avg",
    "away_goals_against_avg",
    "competition_goals_per_match",
)
_SHA256 = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True, slots=True)
class Over25TrainingRow:
    match_id: str
    kickoff_utc: datetime
    features: Mapping[str, float]
    label: int


@dataclass(frozen=True, slots=True)
class Over25LogisticCandidate:
    feature_names: tuple[str, ...]
    means: tuple[float, ...]
    scales: tuple[float, ...]
    coefficients: tuple[float, ...]
    intercept: float
    training_fingerprint: str
    dataset_fingerprint: str
    fit_cutoff_utc: datetime
    training_rows: int
    iterations: int
    training_authorized: bool = True
    evaluation_authorized: bool = False
    forecasting_authorized: bool = False
    production_authorized: bool = False

    def predict_probability(self, features: Mapping[str, float]) -> float:
        vector = _feature_vector(features)
        z = self.intercept + sum(
            coefficient * ((value - mean) / scale)
            for coefficient, value, mean, scale in zip(
                self.coefficients, vector, self.means, self.scales, strict=True
            )
        )
        if z >= 0:
            return 1.0 / (1.0 + math.exp(-z))
        exp_z = math.exp(z)
        return exp_z / (1.0 + exp_z)


def _feature_vector(features: Mapping[str, float]) -> tuple[float, ...]:
    if not isinstance(features, Mapping) or set(features) != set(FEATURES):
        raise ValueError("features must contain exactly the five approved Over 2.5 inputs")
    values = []
    for name in FEATURES:
        value = features[name]
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"{name} must be numeric")
        number = float(value)
        if not math.isfinite(number) or number < 0 or number > 20:
            raise ValueError(f"{name} must be finite and between 0 and 20")
        values.append(number)
    return tuple(values)


def _solve(matrix: list[list[float]], vector: list[float]) -> list[float]:
    """Solve a small dense linear system using pivoted Gauss-Jordan elimination."""
    n = len(vector)
    a = [row[:] + [vector[i]] for i, row in enumerate(matrix)]
    for col in range(n):
        pivot = max(range(col, n), key=lambda row: abs(a[row][col]))
        if abs(a[pivot][col]) < 1e-12:
            raise ArithmeticError("singular logistic Hessian")
        a[col], a[pivot] = a[pivot], a[col]
        divisor = a[col][col]
        a[col] = [value / divisor for value in a[col]]
        for row in range(n):
            if row == col:
                continue
            factor = a[row][col]
            a[row] = [x - factor * y for x, y in zip(a[row], a[col], strict=True)]
    return [a[i][-1] for i in range(n)]


def fit_over25_logistic_candidate(
    rows: Sequence[Over25TrainingRow],
    *,
    dataset_fingerprint: str,
    fit_cutoff_utc: datetime,
    training_authorized: bool = False,
    row_sources: Mapping[str, str] | None = None,
    source_registry: Mapping[str, DataSource] | None = None,
    minimum_rows: int = 200,
    l2_strength: float = 1.0,
    max_iterations: int = 100,
) -> Over25LogisticCandidate:
    """Fit regularized logistic regression on a chronological train partition only."""
    if training_authorized is not True:
        raise PermissionError("explicit training_authorized=True approval is required")
    if not isinstance(rows, Sequence) or isinstance(rows, (str, bytes)):
        raise ValueError("rows must be a sequence of Over25TrainingRow records")
    if not isinstance(row_sources, Mapping) or not isinstance(source_registry, Mapping):
        raise PermissionError("row_sources and source_registry are required for governed model training")
    row_ids = [row.match_id for row in rows if isinstance(row, Over25TrainingRow)]
    if len(row_ids) != len(rows) or len(set(row_ids)) != len(row_ids):
        raise ValueError("training rows must have valid, unique match IDs before source approval")
    if set(row_sources) != set(row_ids):
        raise PermissionError("row_sources must identify exactly one approved source for every training row")
    if any(not isinstance(source_id, str) or not source_id.strip() for source_id in row_sources.values()):
        raise PermissionError("every training row must map to a non-empty source ID")
    for source_id in sorted(set(row_sources.values())):
        source = source_registry.get(source_id)
        if not isinstance(source, DataSource) or source.source_id != source_id:
            raise PermissionError(f"training source {source_id!r} is missing or mismatched in the source registry")
        require_source_permission(source, "model_training")
    if not isinstance(dataset_fingerprint, str) or _SHA256.fullmatch(dataset_fingerprint) is None:
        raise ValueError("dataset_fingerprint must be a lowercase SHA-256 fingerprint")
    if not isinstance(fit_cutoff_utc, datetime) or fit_cutoff_utc.tzinfo is None or fit_cutoff_utc.utcoffset() is None:
        raise ValueError("fit_cutoff_utc must be timezone-aware")
    cutoff = fit_cutoff_utc.astimezone(timezone.utc)
    if len(rows) < minimum_rows:
        raise ValueError(f"at least {minimum_rows} training rows are required")
    if isinstance(minimum_rows, bool) or not isinstance(minimum_rows, int) or minimum_rows < 20:
        raise ValueError("minimum_rows must be an integer >= 20")
    if isinstance(max_iterations, bool) or not isinstance(max_iterations, int) or not 1 <= max_iterations <= 1000:
        raise ValueError("max_iterations must be an integer from 1 to 1000")
    if isinstance(l2_strength, bool) or not isinstance(l2_strength, (int, float)) or not math.isfinite(float(l2_strength)) or l2_strength <= 0:
        raise ValueError("l2_strength must be finite and positive")

    seen: set[str] = set()
    previous: datetime | None = None
    matrix: list[tuple[float, ...]] = []
    labels: list[int] = []
    canonical = []
    for index, row in enumerate(rows):
        if not isinstance(row, Over25TrainingRow):
            raise ValueError(f"rows[{index}] must be Over25TrainingRow")
        if not isinstance(row.match_id, str) or not row.match_id.strip() or row.match_id in seen:
            raise ValueError("training match IDs must be unique and non-empty")
        seen.add(row.match_id)
        if not isinstance(row.kickoff_utc, datetime) or row.kickoff_utc.tzinfo is None or row.kickoff_utc.utcoffset() is None:
            raise ValueError(f"rows[{index}].kickoff_utc must be timezone-aware")
        kickoff = row.kickoff_utc.astimezone(timezone.utc)
        if kickoff >= cutoff:
            raise ValueError(f"training row {row.match_id} is not before fit cutoff")
        if previous is not None and kickoff < previous:
            raise ValueError("training rows must be chronologically ordered")
        previous = kickoff
        if isinstance(row.label, bool) or row.label not in (0, 1):
            raise ValueError(f"rows[{index}].label must be 0 or 1")
        vector = _feature_vector(row.features)
        matrix.append(vector)
        labels.append(int(row.label))
        canonical.append({
            "match_id": row.match_id, "kickoff_utc": kickoff.isoformat(),
            "features": dict(zip(FEATURES, vector, strict=True)), "label": int(row.label),
        })
    if set(labels) != {0, 1}:
        raise ValueError("training partition must contain both Over and Under outcomes")

    count = len(matrix)
    means = [sum(row[j] for row in matrix) / count for j in range(len(FEATURES))]
    scales = []
    for j in range(len(FEATURES)):
        variance = sum((row[j] - means[j]) ** 2 for row in matrix) / count
        scale = math.sqrt(variance)
        scales.append(scale if scale > 1e-9 else 1.0)
    design = [[1.0] + [(row[j] - means[j]) / scales[j] for j in range(len(FEATURES))] for row in matrix]
    dimension = len(FEATURES) + 1
    beta = [0.0] * dimension
    penalty = float(l2_strength)

    iterations = 0
    for iterations in range(1, max_iterations + 1):
        gradient = [0.0] * dimension
        hessian = [[0.0] * dimension for _ in range(dimension)]
        for x, y in zip(design, labels, strict=True):
            z = max(-30.0, min(30.0, sum(b * v for b, v in zip(beta, x, strict=True))))
            p = 1.0 / (1.0 + math.exp(-z))
            error = y - p
            weight = max(1e-9, p * (1.0 - p))
            for j in range(dimension):
                gradient[j] += x[j] * error
                for k in range(dimension):
                    hessian[j][k] += weight * x[j] * x[k]
        for j in range(1, dimension):
            gradient[j] -= penalty * beta[j]
            hessian[j][j] += penalty
        step = _solve(hessian, gradient)
        beta = [b + s for b, s in zip(beta, step, strict=True)]
        if max(abs(value) for value in step) < 1e-8:
            break

    payload = {
        "dataset_fingerprint": dataset_fingerprint,
        "fit_cutoff_utc": cutoff.isoformat(),
        "features": list(FEATURES),
        "row_sources": {match_id: row_sources[match_id] for match_id in sorted(row_sources)},
        "rows": canonical,
    }
    fingerprint = hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    ).hexdigest()
    return Over25LogisticCandidate(
        feature_names=FEATURES, means=tuple(means), scales=tuple(scales),
        coefficients=tuple(beta[1:]), intercept=beta[0],
        training_fingerprint=fingerprint, dataset_fingerprint=dataset_fingerprint,
        fit_cutoff_utc=cutoff, training_rows=count, iterations=iterations,
    )
