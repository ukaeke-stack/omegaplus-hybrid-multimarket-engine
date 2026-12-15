from datetime import datetime, timedelta, timezone

from omegaplus_engine.data.schema_v2 import CanonicalMatchV2
from omegaplus_engine.features.historical_pipeline import build_over_2_5_historical_inputs

UTC = timezone.utc
CUTOFF = datetime(2025, 1, 20, 15, tzinfo=UTC)


def match(match_id, days_ago, home, away, home_goals, away_goals):
    kickoff = CUTOFF - timedelta(days=days_ago)
    return CanonicalMatchV2(
        match_id=match_id, competition_id="league-a", competition_name="League A",
        country="Test", season="2024-25", round=None, match_date=kickoff.date(),
        kickoff_utc=kickoff, date_precision="timestamp", home_team=home, away_team=away,
        home_goals=home_goals, away_goals=away_goals, source="canonical",
        retrieved_at_utc=CUTOFF, upstream_source="provider-a",
        upstream_source_url="https://provider.test/results", upstream_licence="contract-a")


def run(records):
    ids = [row.match_id for row in records]
    identities = {name: f"team:{name.casefold()}" for row in records for name in (row.home_team, row.away_team)}
    identities.update({"Alpha": "team:alpha", "Beta": "team:beta"})
    return build_over_2_5_historical_inputs(
        records, target_match_id="target", competition_id="league-a",
        home_team_id="team:alpha", away_team_id="team:beta",
        team_id_by_name=identities, prediction_at=CUTOFF,
        available_at_by_match_id={mid: CUTOFF - timedelta(hours=1) for mid in ids},
        availability_evidence_by_match_id={mid: f"availability-evidence:{mid}" for mid in ids},
        commercially_approved_match_ids=set(ids))


def test_pipeline_connects_aggregation_to_market_contract():
    records = [
        match("home-1", 5, "Alpha", "Other", 2, 1),
        match("away-1", 4, "Other", "Beta", 1, 2),
        match("league-1", 3, "Gamma", "Delta", 1, 1),
    ]
    result = run(records)
    assert result["valid"] is True
    assert result["production_ready"] is False
    assert result["market_id"] == "over_2_5"
    assert result["historical_eligibility_manifest"]["training_eligible"] is False
    assert result["historical_eligibility_manifest"]["eligible_for_point_in_time_feature_history"] == 3
    assert result["aggregation"]["valid"] is True
    validation = result["market_input_validation"]
    assert validation["valid"] is True
    assert validation["accepted_count"] == 5
    assert validation["missing"] == []


def test_pipeline_fails_closed_when_history_cannot_fill_contract():
    result = run([])
    assert result["valid"] is False
    assert result["production_ready"] is False
    assert result["aggregation"]["valid"] is False
    assert result["market_input_validation"]["valid"] is False
    assert result["market_input_validation"]["accepted_count"] == 0
    assert len(result["market_input_validation"]["missing"]) == 5


def test_pipeline_does_not_turn_unapproved_history_into_valid_inputs():
    records = [match("home-1", 5, "Alpha", "Other", 2, 1)]
    result = build_over_2_5_historical_inputs(
        records, target_match_id="target", competition_id="league-a",
        home_team_id="team:alpha", away_team_id="team:beta",
        team_id_by_name={"Alpha": "team:alpha", "Other": "team:other", "Beta": "team:beta"},
        prediction_at=CUTOFF,
        available_at_by_match_id={"home-1": CUTOFF - timedelta(hours=1)},
        availability_evidence_by_match_id={"home-1": "availability-evidence:home-1"},
        commercially_approved_match_ids=set())
    assert result["valid"] is False
    assert result["aggregation"]["eligible_historical_match_count"] == 0
