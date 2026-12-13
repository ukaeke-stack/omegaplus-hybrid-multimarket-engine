"""Leakage-safe temperature scaling for frozen categorical market forecasts."""
from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass


def _validated_rows(labels: Sequence[int], probabilities: Sequence[Sequence[float]]):
    if not labels or len(labels) != len(probabilities):
        raise ValueError("labels and probabilities must have the same non-zero length")
    try:
        class_count = len(probabilities[0])
    except (TypeError, IndexError) as exc:
        raise ValueError("probability rows must contain at least two classes") from exc
    if class_count < 2:
        raise ValueError("at least two classes are required")
    clean_labels: list[int] = []
    clean_rows: list[list[float]] = []
    for row_index, (label, row) in enumerate(zip(labels, probabilities, strict=True)):
        if isinstance(label, bool) or not isinstance(label, int) or not 0 <= label < class_count:
            raise ValueError(f"labels[{row_index}] is outside the class range")
        if len(row) != class_count:
            raise ValueError(f"probabilities[{row_index}] has inconsistent class count")
        values = []
        for class_index, value in enumerate(row):
            if isinstance(value, bool):
                raise ValueError(f"probabilities[{row_index}][{class_index}] must be finite")
            try:
                number = float(value)
            except (TypeError, ValueError, OverflowError) as exc:
                raise ValueError("probabilities must be finite values in [0, 1]") from exc
            if not math.isfinite(number) or not 0 <= number <= 1:
                raise ValueError("probabilities must be finite values in [0, 1]")
            values.append(number)
        if not math.isclose(sum(values), 1.0, rel_tol=0.0, abs_tol=1e-8):
            raise ValueError(f"probabilities[{row_index}] must sum to one")
        clean_labels.append(label)
        clean_rows.append(values)
    return clean_labels, clean_rows, class_count


def _scale_row(row: Sequence[float], temperature: float) -> list[float]:
    logits = [math.log(max(value, 1e-15)) / temperature for value in row]
    maximum = max(logits)
    exponentials = [math.exp(value - maximum) for value in logits]
    total = sum(exponentials)
    return [value / total for value in exponentials]


def _mean_log_loss(labels: Sequence[int], rows: Sequence[Sequence[float]], temperature: float) -> float:
    return -sum(
        math.log(max(1e-15, _scale_row(row, temperature)[label]))
        for label, row in zip(labels, rows, strict=True)
    ) / len(labels)


@dataclass(frozen=True, slots=True)
class TemperatureScaler:
    """Immutable scalar temperature fitted only on a prior calibration block."""

    temperature: float
    class_count: int
    calibration_sample_size: int

    @classmethod
    def fit(
        cls,
        labels: Sequence[int],
        probabilities: Sequence[Sequence[float]],
        *,
        minimum_samples: int = 20,
    ) -> "TemperatureScaler":
        if isinstance(minimum_samples, bool) or not isinstance(minimum_samples, int) or minimum_samples < 2:
            raise ValueError("minimum_samples must be an integer of at least 2")
        clean_labels, rows, class_count = _validated_rows(labels, probabilities)
        if len(clean_labels) < minimum_samples:
            raise ValueError(
                f"at least {minimum_samples} calibration rows are required; got {len(clean_labels)}"
            )

        # Golden-section search minimizes calibration-block log loss in log(T).
        lower, upper = math.log(0.05), math.log(20.0)
        ratio = (math.sqrt(5.0) - 1.0) / 2.0
        left = upper - ratio * (upper - lower)
        right = lower + ratio * (upper - lower)
        left_loss = _mean_log_loss(clean_labels, rows, math.exp(left))
        right_loss = _mean_log_loss(clean_labels, rows, math.exp(right))
        for _ in range(100):
            if left_loss <= right_loss:
                upper, right, right_loss = right, left, left_loss
                left = upper - ratio * (upper - lower)
                left_loss = _mean_log_loss(clean_labels, rows, math.exp(left))
            else:
                lower, left, left_loss = left, right, right_loss
                right = lower + ratio * (upper - lower)
                right_loss = _mean_log_loss(clean_labels, rows, math.exp(right))
        return cls(math.exp((lower + upper) / 2), class_count, len(clean_labels))

    def transform(self, probabilities: Sequence[Sequence[float]]) -> list[list[float]]:
        if not math.isfinite(self.temperature) or self.temperature <= 0:
            raise ValueError("temperature must be finite and positive")
        transformed = []
        for row_index, row in enumerate(probabilities):
            if len(row) != self.class_count:
                raise ValueError(f"probabilities[{row_index}] has inconsistent class count")
            values = []
            for value in row:
                if isinstance(value, bool):
                    raise ValueError("probabilities must be finite values in [0, 1]")
                try:
                    number = float(value)
                except (TypeError, ValueError, OverflowError) as exc:
                    raise ValueError("probabilities must be finite values in [0, 1]") from exc
                if not math.isfinite(number) or not 0 <= number <= 1:
                    raise ValueError("probabilities must be finite values in [0, 1]")
                values.append(number)
            if not math.isclose(sum(values), 1.0, rel_tol=0.0, abs_tol=1e-8):
                raise ValueError(f"probabilities[{row_index}] must sum to one")
            transformed.append(_scale_row(values, self.temperature))
        return transformed
