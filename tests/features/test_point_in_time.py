from datetime import datetime, timedelta, timezone
import pytest
from omegaplus_engine.data.schema_v2 import CanonicalMatchV2
from omegaplus_engine.features.point_in_time import build_point_in_time_features

UTC = timezone.utc
CUTOFF = datetime(2025, 1, 10, 15, tzinfo=UTC)

def match(mid, kickoff, home="Alpha", away="Beta", hg=2, ag=1, precision="timestamp"):
    return CanonicalMatchV2(
        match_id=mid, competition_id="league-a", competition_name="League A", country="Test",
        season="2024-25", round=None, match_date=kickoff.date(),
        kickoff_utc=kickoff if precision == "timestamp" else None, date_precision=precision,
        home_team=home, away_team=away, home_goals=hg, away_goals=ag, source="authorized-test",
        retrieved_at_utc=datetime(2026, 1, 1, tzinfo=UTC), upstream_source="Test",
        upstream_source_url="https://example.test", upstream_licence="test-only")

def build(rows, available):
    return build_point_in_time_features(rows, target_match_id="target", competition_id="league-a",
        home_team="Alpha", away_team="Beta", prediction_at=CUTOFF,
        available_at_by_match_id=available)

def test_strict_cutoff_availability_and_target_exclusion():
    prior=match("prior", CUTOFF-timedelta(days=2), hg=3, ag=0)
    rows=[prior, match("same", CUTOFF), match("future", CUTOFF+timedelta(minutes=1)),
          match("late", CUTOFF-timedelta(days=1)), match("target", CUTOFF+timedelta(hours=1))]
    available={"prior":CUTOFF-timedelta(days=1), "same":CUTOFF-timedelta(days=1),
               "future":CUTOFF-timedelta(days=1), "late":CUTOFF+timedelta(seconds=1),
               "target":CUTOFF-timedelta(days=1)}
    result=build(rows, available)
    assert result["home_team"]["overall"]["matches"] == 1
    assert result["home_team"]["overall"]["goals_for_avg"] == 3.0
    assert result["eligibility"]["historical_matches_considered"] == 1

def test_date_only_rows_are_excluded():
    row=match("date", CUTOFF-timedelta(days=1), precision="date")
    result=build([row], {"date":CUTOFF-timedelta(days=2)})
    assert result["home_team"]["overall"]["matches"] == 0
    assert result["eligibility"]["date_only_excluded"] == 1

def test_missing_availability_evidence_excludes_row():
    row=match("unknown", CUTOFF-timedelta(days=1))
    assert build([row], {})["home_team"]["overall"]["matches"] == 0

def test_empty_history_returns_null_rates_not_zero():
    result=build([], {})
    assert result["home_team"]["overall"]["matches"] == 0
    assert result["home_team"]["overall"]["goals_for_avg"] is None
    assert result["competition"]["goals_per_match"] is None

def test_venue_and_h2h_features_are_separate():
    rows=[match("h", CUTOFF-timedelta(days=4), home="Alpha", away="Other", hg=2, ag=0),
          match("a", CUTOFF-timedelta(days=3), home="Other", away="Beta", hg=1, ag=1),
          match("hh", CUTOFF-timedelta(days=2), home="Beta", away="Alpha", hg=0, ag=1)]
    result=build(rows, {r.match_id:CUTOFF-timedelta(days=1) for r in rows})
    assert result["home_team"]["at_home"]["matches"] == 1
    assert result["away_team"]["away"]["matches"] == 1
    assert result["head_to_head"]["matches"] == 1

def test_naive_cutoff_and_invalid_window_rejected():
    with pytest.raises(ValueError, match="timezone-aware"):
        build_point_in_time_features([], target_match_id="target", competition_id="league-a",
            home_team="Alpha", away_team="Beta", prediction_at=datetime(2025,1,10),
            available_at_by_match_id={})
    with pytest.raises(ValueError, match="at least 1"):
        build_point_in_time_features([], target_match_id="target", competition_id="league-a",
            home_team="Alpha", away_team="Beta", prediction_at=CUTOFF,
            available_at_by_match_id={}, window=0)
