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

def test_csv_ingestion_records_reconcile_across_provider_ids_and_timezone_offsets():
    from datetime import timedelta
    from omegaplus_engine.data.reconciliation import reconcile_provider_records

    left = parse_match_rows([row(
        match_id="csv-provider-a",
        kickoff_utc="2025-08-01T15:00:00Z",
        retrieved_at_utc="2025-08-02T00:00:00Z",
        season="2025-26",
    )])
    right = parse_match_rows([row(
        match_id="csv-provider-b",
        source="provider-b",
        kickoff_utc="2025-08-01T16:00:00+01:00",
        retrieved_at_utc="2025-08-02T01:00:00+01:00",
        season="2025/26",
    )])

    result = reconcile_provider_records(
        left, right, kickoff_tolerance=timedelta(0)
    )
    assert len(result.matched) == 1
    assert result.matched[0].left.match_id == "csv-provider-a"
    assert result.matched[0].right.match_id == "csv-provider-b"
    assert result.matched[0].kickoff_delta_seconds == 0


def test_csv_ingestion_preserves_unknown_season_and_does_not_guess_it():
    from omegaplus_engine.data.reconciliation import reconcile_provider_records

    unknown = parse_match_rows([row(match_id="csv-unknown-season")])
    known = parse_match_rows([row(
        match_id="csv-known-season",
        source="provider-b",
        season="2025-26",
    )])
    result = reconcile_provider_records(unknown, known)
    assert result.matched == ()
    assert result.unmatched_left_ids == ("csv-unknown-season",)
    assert result.unmatched_right_ids == ("csv-known-season",)



def test_csv_ingestion_preserves_and_validates_explicit_sport_scope():
    match = parse_match_rows([row(sport_id="football")])[0]
    assert match.sport_id == "football"
    with pytest.raises(ValueError, match="unknown sport_id"):
        parse_match_rows([row(sport_id="rugby_union")])


def test_provider_match_ids_can_repeat_across_sports_but_not_within_one_sport():
    football = row(match_id="shared-provider-id", sport_id="football")
    basketball = row(
        match_id="shared-provider-id", sport_id="basketball",
        competition="Example Basketball League",
    )
    parsed = parse_match_rows([football, basketball])
    assert [match.sport_id for match in parsed] == ["football", "basketball"]

    with pytest.raises(ValueError, match="duplicate match_id"):
        parse_match_rows([football, football])
