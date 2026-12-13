"""Explicit chronological partitions for model development and final testing."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from collections.abc import Sequence

from omegaplus_engine.data.ingest import MatchRecord


@dataclass(frozen=True, slots=True)
class ChronologicalPartitions:
    training: tuple[MatchRecord, ...]
    validation: tuple[MatchRecord, ...]
    test: tuple[MatchRecord, ...]
    training_end_utc: datetime
    validation_end_utc: datetime


def _utc(value: datetime, name: str) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")
    return value.astimezone(timezone.utc)


def chronological_partitions(
    records: Sequence[MatchRecord],
    *,
    training_end_utc: datetime,
    validation_end_utc: datetime,
) -> ChronologicalPartitions:
    """Partition settled records by kickoff into non-overlapping time windows.

    Boundaries are exclusive: training < train_end; validation is
    train_end <= kickoff < validation_end; test >= validation_end.
    The returned test set is a distinct tuple so callers can freeze choices
    before evaluating it. This function does not itself enforce one-time use.
    """
    train_end = _utc(training_end_utc, "training_end_utc")
    validation_end = _utc(validation_end_utc, "validation_end_utc")
    if validation_end <= train_end:
        raise ValueError("validation_end_utc must be later than training_end_utc")

    seen: set[str] = set()
    for row in records:
        if not isinstance(row, MatchRecord):
            raise TypeError("records must contain only MatchRecord instances")
        if row.match_id in seen:
            raise ValueError(f"duplicate match_id {row.match_id!r}")
        seen.add(row.match_id)
        _utc(row.kickoff_utc, "record kickoff_utc")
        _utc(row.retrieved_at_utc, "record retrieved_at_utc")

    ordered = sorted(records, key=lambda row: (row.kickoff_utc, row.match_id))
    training = tuple(row for row in ordered if _utc(row.kickoff_utc, "kickoff") < train_end)
    validation = tuple(
        row for row in ordered
        if train_end <= _utc(row.kickoff_utc, "kickoff") < validation_end
    )
    test = tuple(row for row in ordered if _utc(row.kickoff_utc, "kickoff") >= validation_end)
    if not training or not validation or not test:
        raise ValueError("training, validation, and test partitions must all be non-empty")
    return ChronologicalPartitions(training, validation, test, train_end, validation_end)
