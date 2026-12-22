from datetime import timezone

import pytest

from omegaplus_engine.data.ingest import parse_match_rows


def row(**overrides):
    values = {
        "match_id": "provider-001",
        "kickoff_utc": "2025-08-01T15:00:00Z",
        "competition": "Example League",
        "home_team": "Home FC",
        "away_team": "Away FC",
        "home_goals": "2",
        "away_goals": "1",
        "source": "provider-export",
        "retrieved_at_utc": "2025-08-02T00:00:00Z",
    }
    values.update(overrides)
    return values


def test_parse_normalizes_timestamps_and_derives_over_25():
    match = parse_match_rows([row()])[0]
    assert match.kickoff_utc.tzinfo == timezone.utc
    assert match.over_2_5 is True


def test_rejects_duplicate_match_ids():
    with pytest.raises(ValueError, match="duplicate match_id"):
        parse_match_rows([row(), row()])


def test_rejects_naive_timestamp():
    with pytest.raises(ValueError, match="must include a timezone"):
        parse_match_rows([row(kickoff_utc="2025-08-01T15:00:00")])


def test_rejects_negative_score():
    with pytest.raises(ValueError, match="cannot be negative"):
        parse_match_rows([row(home_goals="-1")])


def test_rejects_retrieval_before_kickoff():
    with pytest.raises(ValueError, match="precedes kickoff"):
        parse_match_rows([row(retrieved_at_utc="2025-07-31T00:00:00Z")])

def test_optional_season_is_preserved_when_supplied():
    match = parse_match_rows([row(season="2025-26")])[0]
    assert match.season == "2025-26"


def test_missing_optional_season_remains_unknown():
    match = parse_match_rows([row()])[0]
    assert match.season is None
