"""Chronological dataset splitting utilities."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Sequence, TypeVar

T = TypeVar("T")


@dataclass(frozen=True, slots=True)
class TemporalSplit:
    train: tuple[T, ...]
    validation: tuple[T, ...]
    test: tuple[T, ...]
    train_end: datetime
    validation_end: datetime


def chronological_split(
    records: Sequence[T],
    *,
    timestamp,
    train_fraction: float = 0.70,
    validation_fraction: float = 0.15,
) -> TemporalSplit[T]:
    """Split records in time order without separating identical kickoff times.

    Fractions are applied to the number of unique timestamps. The final
    chronological block is the test set. The caller must ensure that all
    features were generated using information available at the forecast cutoff.
    """
    if not 0 < train_fraction < 1:
        raise ValueError("train_fraction must be between 0 and 1")
    if not 0 < validation_fraction < 1:
        raise ValueError("validation_fraction must be between 0 and 1")
    if train_fraction + validation_fraction >= 1:
        raise ValueError("train_fraction + validation_fraction must be below 1")
    if len(records) < 3:
        raise ValueError("at least three records are required")

    ordered = sorted(records, key=timestamp)
    times = sorted({timestamp(item) for item in ordered})
    if len(times) < 3:
        raise ValueError("at least three distinct timestamps are required")

    train_end_index = max(1, int(len(times) * train_fraction))
    validation_end_index = max(
        train_end_index + 1,
        int(len(times) * (train_fraction + validation_fraction)),
    )
    if validation_end_index >= len(times):
        validation_end_index = len(times) - 1
    if train_end_index >= validation_end_index:
        raise ValueError("not enough distinct timestamps for three non-empty splits")

    train_end = times[train_end_index - 1]
    validation_end = times[validation_end_index - 1]
    train = tuple(item for item in ordered if timestamp(item) <= train_end)
    validation = tuple(
        item for item in ordered
        if train_end < timestamp(item) <= validation_end
    )
    test = tuple(item for item in ordered if timestamp(item) > validation_end)

    if not train or not validation or not test:
        raise ValueError("unable to produce three non-empty chronological splits")

    return TemporalSplit(
        train=train,
        validation=validation,
        test=test,
        train_end=train_end,
        validation_end=validation_end,
    )