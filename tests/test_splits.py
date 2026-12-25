from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.validation.splits import chronological_split


@dataclass(frozen=True)
class Record:
    kickoff: datetime
    value: int


def test_split_is_chronological_and_non_empty():
    start = datetime(2025, 1, 1, tzinfo=timezone.utc)
    rows = [Record(start + timedelta(days=i), i) for i in range(20)]
    result = chronological_split(rows, timestamp=lambda item: item.kickoff)
    assert result.train[-1].kickoff <= result.validation[0].kickoff
    assert result.validation[-1].kickoff < result.test[0].kickoff
    assert len(result.train) + len(result.validation) + len(result.test) == 20


def test_identical_timestamps_are_not_split_across_sets():
    start = datetime(2025, 1, 1, tzinfo=timezone.utc)
    rows = [Record(start + timedelta(days=i // 2), i) for i in range(20)]
    result = chronological_split(rows, timestamp=lambda item: item.kickoff)
    sets = (result.train, result.validation, result.test)
    for timestamp in {item.kickoff for item in rows}:
        appearances = sum(
            any(item.kickoff == timestamp for item in group) for group in sets
        )
        assert appearances == 1


def test_rejects_invalid_fractions():
    with pytest.raises(ValueError, match="below 1"):
        chronological_split(
            [1, 2, 3],
            timestamp=lambda item: item,
            train_fraction=0.8,
            validation_fraction=0.2,
        )