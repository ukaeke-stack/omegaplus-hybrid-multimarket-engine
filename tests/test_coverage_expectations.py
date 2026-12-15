from dataclasses import replace
from datetime import datetime, timezone

import pytest

from omegaplus_engine.data.coverage import SeasonCoverage, summarize_season_coverage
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
    with pytest.raises(ValueError, match="duplicate coverage expectation"):
        evaluate_coverage_expectations([], [expected, expected])


@pytest.mark.parametrize("value", [0, -1, True, 1.5, "2"])
def test_minimum_matches_must_be_a_positive_integer(value):
    with pytest.raises(ValueError, match="positive integer"):
        CoverageExpectation("League A", "2025-26", value)


@pytest.mark.parametrize("competition,season", [
    ("", "2025-26"), ("  ", "2025-26"), (None, "2025-26"),
    ("League A", ""), ("League A", None),
])
def test_competition_and_season_must_be_non_empty_strings(competition, season):
    with pytest.raises(ValueError):
        CoverageExpectation(competition, season, 1)


def test_duplicate_observed_strata_are_rejected_instead_of_overwritten():
    first = SeasonCoverage("League A", "2025-26", 2, {}, datetime.now(timezone.utc),
                           datetime.now(timezone.utc))
    second = replace(first, match_count=99)
    with pytest.raises(ValueError, match="duplicate observed coverage stratum"):
        evaluate_coverage_expectations([first, second], [
            CoverageExpectation("League A", "2025-26", 3)
        ])


@pytest.mark.parametrize("count", [-1, True, 1.5])
def test_observed_match_count_must_be_non_negative_integer(count):
    item = SeasonCoverage("League A", "2025-26", count, {}, datetime.now(timezone.utc),
                          datetime.now(timezone.utc))
    with pytest.raises(ValueError, match="non-negative integer"):
        evaluate_coverage_expectations([item], [])


def test_rejects_wrong_observed_and_expectation_record_types():
    with pytest.raises(ValueError, match="SeasonCoverage"):
        evaluate_coverage_expectations([{}], [])
    with pytest.raises(ValueError, match="CoverageExpectation"):
        evaluate_coverage_expectations([], [{}])


def test_empty_observations_remain_below_minimum():
    result = evaluate_coverage_expectations([], [
        CoverageExpectation("League A", "2025-26", 1)
    ])
    assert result[0].observed_matches == 0
    assert result[0].status == "below_minimum"
