from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.data.schema_v2 import CanonicalMatchV2
from omegaplus_engine.data.historical_eligibility import build_historical_eligibility_manifest

UTC = timezone.utc
CUTOFF = datetime(2025, 2, 1, 12, tzinfo=UTC)


def match(match_id="m1", *, precision="timestamp", home="Alpha", away="Beta"):
    kickoff = CUTOFF - timedelta(days=2) if precision == "timestamp" else None
    match_date = kickoff.date() if kickoff else CUTOFF.date() - timedelta(days=2)
    return CanonicalMatchV2(
        match_id=match_id, competition_id="league-a", competition_name="League A",
        country="Test", season="2024-25", round=None, match_date=match_date,
        kickoff_utc=kickoff, date_precision=precision, home_team=home, away_team=away,
        home_goals=2, away_goals=1, source="canonical",
        retrieved_at_utc=CUTOFF, upstream_source="provider-a",
        upstream_source_url="https://provider.test/results", upstream_licence="licence-a",
    )


def build(rows, **overrides):
    ids = [row.match_id for row in rows]
    args = {
        "dataset_cutoff": CUTOFF,
        "available_at_by_match_id": {mid: CUTOFF - timedelta(days=1) for mid in ids},
        "availability_evidence_by_match_id": {mid: f"evidence:{mid}" for mid in ids},
        "commercially_approved_match_ids": set(ids),
        "team_id_by_name": {"Alpha": "team:alpha", "Beta": "team:beta"},
    }
    args.update(overrides)
    return build_historical_eligibility_manifest(rows, **args)


def test_manifest_marks_only_fully_evidenced_rows_eligible():
    result = build([match()])
    assert result["record_count"] == 1
    assert result["eligible_for_point_in_time_feature_history"] == 1
    assert result["entries"][0]["eligible_for_point_in_time_feature_history"] is True
    assert result["training_eligible"] is False


def test_date_only_row_is_excluded_even_with_approval_and_availability():
    result = build([match(precision="date")])
    assert result["eligible_for_point_in_time_feature_history"] == 0
    assert "timestamp_precision_required" in result["entries"][0]["exclusion_reasons"]


def test_missing_rights_and_availability_fail_closed():
    row = match()
    result = build(
        [row],
        commercially_approved_match_ids=set(),
        available_at_by_match_id={},
        availability_evidence_by_match_id={},
    )
    reasons = result["entries"][0]["exclusion_reasons"]
    assert "commercial_rights_not_approved" in reasons
    assert "availability_evidence_missing" in reasons


def test_availability_before_kickoff_is_rejected():
    row = match()
    result = build(
        [row],
        available_at_by_match_id={row.match_id: row.kickoff_utc - timedelta(minutes=1)},
    )
    assert "availability_precedes_kickoff" in result["entries"][0]["exclusion_reasons"]


def test_unresolved_team_identity_is_rejected():
    result = build([match()], team_id_by_name={"Alpha": "team:alpha"})
    assert "team_identity_unresolved" in result["entries"][0]["exclusion_reasons"]


def test_aliases_normalize_but_conflicting_aliases_fail():
    row = match(home="Alpha FC")
    result = build(
        [row],
        team_id_by_name={" Alpha  FC ": "team:alpha", "Beta": "team:beta"},
    )
    assert result["entries"][0]["home_team_id"] == "team:alpha"
    with pytest.raises(ValueError, match="conflicting team identity aliases"):
        build(
            [row],
            team_id_by_name={
                "Alpha FC": "team:alpha", " alpha fc ": "team:other",
                "Beta": "team:beta",
            },
        )


def test_fingerprint_is_stable_and_changes_when_evidence_changes():
    row = match()
    first = build([row])
    second = build([row])
    changed = build(
        [row],
        availability_evidence_by_match_id={"m1": "evidence:revised"},
    )
    assert first["dataset_fingerprint"] == second["dataset_fingerprint"]
    assert first["dataset_fingerprint"] != changed["dataset_fingerprint"]


def test_duplicate_match_ids_and_naive_cutoff_are_rejected():
    row = match()
    with pytest.raises(ValueError, match="duplicate match_id"):
        build([row, row])
    with pytest.raises(ValueError, match="timezone-aware"):
        build_historical_eligibility_manifest(
            [row], dataset_cutoff=datetime(2025, 2, 1),
            available_at_by_match_id={}, availability_evidence_by_match_id={},
            commercially_approved_match_ids=set(),
            team_id_by_name={"Alpha": "team:alpha", "Beta": "team:beta"},
        )


def test_availability_at_cutoff_is_not_pre_cutoff_evidence():
    row = match()
    result = build(
        [row],
        available_at_by_match_id={row.match_id: CUTOFF},
    )
    assert "not_available_by_dataset_cutoff" in result["entries"][0]["exclusion_reasons"]


def test_empty_history_produces_empty_non_training_manifest():
    result = build([])
    assert result["record_count"] == 0
    assert result["eligible_for_point_in_time_feature_history"] == 0
    assert result["training_eligible"] is False
