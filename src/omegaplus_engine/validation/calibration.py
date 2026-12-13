"""Leakage-safe multiclass temperature scaling for frozen market forecasts.

Fit this calibrator only on a chronological calibration block. Keep the later
test block untouched until the temperature has been selected and frozen.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from collections.abc import Sequence


def _validated_rows(y_true: Sequence[int], probabilities: Sequence[Sequence[float]]):
    if not y_true or len(y_true) != len(probabilities):
        raise ValueError("y_true and probabilities must have the same non-zero length")
    class_count = len(probabilities[0])
    if class_count < 2:
        raise ValueError("at least two classes are required")
    labels: list[int] = []
    rows: list[list[float]] = []
    for row_index, (label, row) in enumerate(zip(y_true, probabilities, strict=True)):
        if isinstance(label, bool) or not isinstance(label, int) or not 0 <= label < class_count:
            raise ValueError(f"y_true[{row_index}] is outside the class range")
        if len(row) != class_count:
            raise ValueError(f"probabilities[{row_index}] has inconsistent class count")
        values = []
        for class_index, value in enumerate(row):
            if isinstance(value, bool):
                raise ValueError(f"probabilities[{row_index}][{class_index}] must be finite")
            try:
                number = float(value)
            except (TypeError, ValueError, OverflowError) as exc:
                raise ValueError(
                    f"probabilities[{row_index}][{class_index}] must be finite"
                ) from exc
            if not math.isfinite(number) or not 0.0 <= number <= 1.0:
                raise ValueError(f"probabilities[{row_index}][{class_index}] must be in [0, 1]")
            values.append(number)
        if not math.isclose(sum(values), 1.0, rel_tol=0.0, abs_tol=1e-8):
            raise ValueError(f"probabilities[{row_index}] must sum to 1")
        labels.append(label)
        rows.append(values)
    return labels, rows, class_count


def _scaled_row(row: Sequence[float], temperature: float) -> list[float]:
    # Clipping only protects log(0); it does not alter the fitted input rows.
    logits = [math.log(max(value, 1e-15)) / temperature for value in row]
    maximum = max(logits)
    exponentials = [math.exp(value - maximum) for value in logits]
    total = sum(exponentials)
    return [value / total for value in exponentials]


def _mean_log_loss(labels: Sequence[int], rows: Sequence[Sequence[float]], temperature: float) -> float:
    return -sum(
        math.log(max(1e-15, _scaled_row(row, temperature)[label]))
        for label, row in zip(labels, rows, strict=True)
    ) / len(labels)


@dataclass(frozen=True, slots=True)
class TemperatureScaler:
    """Immutable fitted scalar temperature for a fixed multiclass output shape."""

    temperature: float
    class_count: int
    calibration_sample_size: int

    @classmethod
    def fit(
        cls,
        y_true: Sequence[int],
        probabilities: Sequence[Sequence[float]],
        *,
        minimum_samples: int = 20,
    ) -> "TemperatureScaler":
        """Fit one global temperature using calibration labels and predictions only.

        The default minimum of 20 is a basic guardrail, not a claim of statistical
        sufficiency. Model selection and final reporting must use a later,
        untouched chronological test period.
        """
        if isinstance(minimum_samples, bool) or not isinstance(minimum_samples, int) or minimum_samples < 2:
            raise ValueError("minimum_samples must be an integer of at least 2")
        labels, rows, class_count = _validated_rows(y_true, probabilities)
        if len(labels) < minimum_samples:
            raise ValueError(
                f"at least {minimum_samples} calibration rows are required; got {len(labels)}"
            )

        # Golden-section search over log-temperature keeps T positive and bounds
        # extreme corrections. The objective is calibration-set multiclass log loss.
        lower, upper = math.log(0.05), math.log(20.0)
        ratio = (math.sqrt(5.0) - 1.0) / 2.0
        left = upper - ratio * (upper - lower)
        right = lower + ratio * (upper - lower)
        left_loss = _mean_log_loss(labels, rows, math.exp(left))
        right_loss = _mean_log_loss(labels, rows, math.exp(right))
        for _ in range(100):
            if left_loss <= right_loss:
                upper, right, right_loss = right, left, left_loss
                left = upper - ratio * (upper - lower)
                left_loss = _mean_log_loss(labels, rows, math.exp(left))
            else:
                lower, left, left_loss = left, right, right_loss
                right = lower + ratio * (upper - lower)
                right_loss = _mean_log_loss(labels, rows, math.exp(right))
        temperature = math.exp((lower + upper) / 2.0)
        return cls(temperature, class_count, len(labels))

    def transform(self, probabilities: Sequence[Sequence[float]]) -> list[list[float]]:
        """Apply the frozen temperature; this method never reads outcome labels."""
        if self.temperature <= 0 or not math.isfinite(self.temperature):
            raise ValueError("temperature must be finite and positive")
        if isinstance(self.class_count, bool) or self.class_count < 2:
            raise ValueError("class_count must be at least 2")
        transformed = []
        for row_index, row in enumerate(probabilities):
            if len(row) != self.class_count:
                raise ValueError(f"probabilities[{row_index}] has inconsistent class count")
            values = []
            for class_index, value in enumerate(row):
                if isinstance(value, bool):
                    raise ValueError(f"probabilities[{row_index}][{class_index}] must be finite")
                try:
                    number = float(value)
                except (TypeError, ValueError, OverflowError) as exc:
                    raise ValueError("probabilities must be finite values in [0, 1]") from exc
                if not math.isfinite(number) or not 0.0 <= number <= 1.0:
                    raise ValueError("probabilities must be finite values in [0, 1]")
                values.append(number)
            if not math.isclose(sum(values), 1.0, rel_tol=0.0, abs_tol=1e-8):
                raise ValueError(f"probabilities[{row_index}] must sum to 1")
            transformed.append(_scaled_row(values, self.temperature))
        return transformed
