from datetime import datetime, timedelta, timezone
import pytest

from omegaplus_engine.data.schema_v2 import CanonicalMatchV2
from omegaplus_engine.features.historical_aggregation import aggregate_over_2_5_inputs

UTC = timezone.utc
CUTOFF = datetime(2025, 1, 20, 15, tzinfo=UTC)


def match(mid, days, home="Alpha", away="Beta", hg=2, ag=1, comp="league-a", precision="timestamp"):
    kickoff = CUTOFF - timedelta(days=days) if precision == "timestamp" else None
    return CanonicalMatchV2(
        match_id=mid, competition_id=comp, competition_name="League", country="Test",
        season="2024-25", round=None, match_date=(kickoff or CUTOFF).date(),
        kickoff_utc=kickoff, date_precision=precision, home_team=home, away_team=away,
        home_goals=hg, away_goals=ag, source="canonical", retrieved_at_utc=CUTOFF,
        upstream_source="provider-a", upstream_source_url="https://provider.test/data",
        upstream_licence="commercial-contract-v1")


def aggregate(rows, *, approved=None, available=None, evidence=None, **kwargs):
    ids = [row.match_id for row in rows]
    identities = {name: f"team:{name.casefold()}" for row in rows for name in (row.home_team, row.away_team)}
    identities.update({"Alpha": "team:alpha", "Alpha FC": "team:alpha", "Beta": "team:beta"})
    return aggregate_over_2_5_inputs(
        rows, target_match_id="target", competition_id="league-a",
        home_team_id="team:alpha", away_team_id="team:beta",
        team_id_by_name=identities, prediction_at=CUTOFF,
        available_at_by_match_id=(
            {mid: CUTOFF-timedelta(hours=1) for mid in ids} if available is None else available
        ),
        availability_evidence_by_match_id=(
            {mid: f"evidence:{mid}" for mid in ids} if evidence is None else evidence
        ),
        commercially_approved_match_ids=set(ids) if approved is None else approved,
        **kwargs)


def test_calculates_five_market_inputs_with_provenance():
    rows = [
        match("h1", 5, "Alpha", "Other", 3, 1),
        match("a1", 4, "Other", "Beta", 1, 2),
        match("c1", 3, "Gamma", "Delta", 0, 2),
    ]
    result = aggregate(rows)
    assert result["valid"] is True
    assert result["production_ready"] is False
    features = {row["feature_key"]: row for row in result["features"]}
    assert features["home_goals_for_avg"]["value"] == 3
    assert features["home_goals_against_avg"]["value"] == 1
    assert features["away_goals_for_avg"]["value"] == 2
    assert features["away_goals_against_avg"]["value"] == 1
    assert features["competition_goals_per_match"]["value"] == 3
    assert features["home_goals_for_avg"]["availability_evidence_refs"] == ["evidence:h1"]


def test_excludes_target_future_same_time_unapproved_and_wrong_competition():
    rows = [
        match("prior", 3, "Alpha", "Other", 2, 0),
        match("target", 1, "Alpha", "Beta", 5, 0),
        match("future", -1, "Alpha", "Other", 4, 0),
        match("same", 0, "Alpha", "Other", 3, 0),
        match("unapproved", 2, "Alpha", "Other", 9, 0),
        match("other-league", 2, "Alpha", "Other", 8, 0, comp="league-b"),
    ]
    result = aggregate(rows, approved={"prior", "future", "same", "other-league"})
    assert result["eligible_historical_match_count"] == 1
    assert result["features"][0]["value"] == 2


def test_missing_availability_or_evidence_excludes_rows():
    row = match("m1", 2, "Alpha", "Other", 2, 0)
    result = aggregate([row], available={}, evidence={})
    assert result["valid"] is False
    assert result["features"][0]["value"] is None


def test_date_only_rows_are_excluded_without_inventing_kickoff():
    row = match("date-only", 2, precision="date")
    result = aggregate([row])
    assert result["eligible_historical_match_count"] == 0
    assert result["valid"] is False


def test_empty_history_returns_null_not_zero():
    result = aggregate([])
    assert all(item["value"] is None for item in result["features"])
    assert result["eligible_historical_match_count"] == 0


def test_stale_or_future_availability_is_excluded():
    row = match("m1", 2, "Alpha", "Other", 2, 0)
    result = aggregate([row], available={"m1": CUTOFF}, evidence={"m1": "evidence:m1"})
    assert result["features"][0]["value"] is None


def test_availability_before_match_kickoff_is_invalid_evidence():
    row = match("m1", 2, "Alpha", "Other", 2, 0)
    with pytest.raises(ValueError, match="predates kickoff"):
        aggregate([row], available={"m1": row.kickoff_utc-timedelta(minutes=1)},
                  evidence={"m1": "evidence:m1"})


def test_duplicate_historical_match_ids_rejected():
    row = match("m1", 2)
    with pytest.raises(ValueError, match="duplicate match_id"):
        aggregate([row, row])


def test_invalid_window_and_team_identity_rejected():
    with pytest.raises(ValueError, match="team_window"):
        aggregate([], team_window=0)
    with pytest.raises(ValueError, match="must differ"):
        aggregate_over_2_5_inputs(
            [], target_match_id="target", competition_id="league-a",
            home_team_id="team:alpha", away_team_id="team:alpha",
            team_id_by_name={"Alpha": "team:alpha"}, prediction_at=CUTOFF,
            available_at_by_match_id={}, availability_evidence_by_match_id={},
            commercially_approved_match_ids=set())


def test_missing_rights_set_is_not_implicitly_approved():
    row = match("m1", 2, "Alpha", "Other", 2, 0)
    result = aggregate([row], approved=set())
    assert result["features"][0]["value"] is None


def test_team_aliases_resolve_to_the_same_stable_identity():
    rows = [match("alias", 2, "Alpha FC", "Other", 4, 1)]
    result = aggregate(rows, team_window=1)
    assert result["features"][0]["value"] == 4


def test_missing_target_team_identity_mapping_is_rejected():
    with pytest.raises(ValueError, match="resolve both target teams"):
        aggregate_over_2_5_inputs(
            [], target_match_id="target", competition_id="league-a",
            home_team_id="team:alpha", away_team_id="team:beta",
            team_id_by_name={"Alpha": "team:alpha"}, prediction_at=CUTOFF,
            available_at_by_match_id={}, availability_evidence_by_match_id={},
            commercially_approved_match_ids=set())


def test_conflicting_normalized_team_alias_is_rejected():
    with pytest.raises(ValueError, match="ambiguous team-name mapping"):
        aggregate_over_2_5_inputs(
            [], target_match_id="target", competition_id="league-a",
            home_team_id="team:alpha", away_team_id="team:beta",
            team_id_by_name={"Alpha": "team:alpha", " alpha ": "team:other", "Beta": "team:beta"},
            prediction_at=CUTOFF, available_at_by_match_id={},
            availability_evidence_by_match_id={}, commercially_approved_match_ids=set())
