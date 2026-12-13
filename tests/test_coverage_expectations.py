from datetime import datetime, timezone

import pytest

from omegaplus_engine.data.coverage import summarize_season_coverage
from omegaplus_engine.data.coverage_expectations import (
    CoverageExpectation,
    evaluate_coverage_expectations,
)
from omegaplus_engine.data.ingest import MatchRecord


def _record(match_id: str) -> MatchRecord:
    kickoff = datetime(2025, 8, 1, tzinfo=timezone.utc)
    return MatchRecord(match_id, kickoff, "League A", f"Home {match_id}",
                       f"Away {match_id}", 1, 0, "source-a",
                       datetime(2025, 8, 2, tzinfo=timezone.utc))


def test_threshold_met_and_below_minimum_are_explicit():
    observed = summarize_season_coverage([_record("1"), _record("2")])
    result = evaluate_coverage_expectations(observed, [
        CoverageExpectation("League A", "2025-26", 2),
        CoverageExpectation("League A", "2024-25", 1),
    ])
    assert [item.status for item in result] == ["meets_minimum", "below_minimum"]
    assert [item.observed_matches for item in result] == [2, 0]


def test_duplicate_expectations_are_rejected():
    expected = CoverageExpectation("League A", "2025-26", 1)
    with pytest.raises(ValueError, match="duplicate"):
        evaluate_coverage_expectations([], [expected, expected])


def test_invalid_threshold_is_rejected():
    with pytest.raises(ValueError, match="minimum_matches"):
        CoverageExpectation("League A", "2025-26", 0)
