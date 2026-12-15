from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.data.historical_eligibility import build_historical_eligibility_manifest
from omegaplus_engine.data.schema_v2 import CanonicalMatchV2
from omegaplus_engine.features.point_in_time_assembly import build_point_in_time_feature_assembly

UTC = timezone.utc
BASE = datetime(2025, 1, 1, 12, tzinfo=UTC)


def match(mid, days, home="Alpha", away="Beta", hg=2, ag=1):
    kickoff = BASE + timedelta(days=days)
    return CanonicalMatchV2(
        match_id=mid, competition_id="league-a", competition_name="League A",
        country="Test", season="2024-25", round=None, match_date=kickoff.date(),
        kickoff_utc=kickoff, date_precision="timestamp", home_team=home, away_team=away,
        home_goals=hg, away_goals=ag, source="test", retrieved_at_utc=BASE + timedelta(days=100),
        upstream_source="test-provider", upstream_source_url="https://example.test/source",
        upstream_licence="test-only",
    )


def build(rows, targets):
    available = {row.match_id: row.kickoff_utc + timedelta(hours=2) for row in rows}
    evidence = {row.match_id: f"evidence:{row.match_id}" for row in rows}
    teams = {"Alpha": "team-alpha", "Beta": "team-beta", "Gamma": "team-gamma"}
    manifest = build_historical_eligibility_manifest(
        rows, dataset_cutoff=BASE + timedelta(days=50), available_at_by_match_id=available,
        availability_evidence_by_match_id=evidence,
        commercially_approved_match_ids={row.match_id for row in rows},
        team_id_by_name=teams,
    )
    return build_point_in_time_feature_assembly(
        rows, eligibility_manifest=manifest, target_match_ids=targets
    )


def test_each_target_uses_only_prior_kickoff_and_prior_availability():
    rows = [
        match("old", 1, home="Alpha", away="Gamma", hg=3, ag=0),
        match("target-a", 3, home="Alpha", away="Beta", hg=4, ag=2),
        match("target-b", 5, home="Alpha", away="Beta", hg=0, ag=0),
    ]
    result = build(rows, ["target-a", "target-b"])
    first, second = result["feature_rows"]
    assert first["features"]["home_team_overall"]["matches"] == 1
    assert second["features"]["home_team_overall"]["matches"] == 2
    assert [x["match_id"] for x in second["provenance"]["home_team_overall"]] == ["old", "target-a"]
    assert "home_goals" not in first and "away_goals" not in first


def test_equal_kickoff_and_availability_at_target_kickoff_are_excluded():
    target = match("target", 4)
    equal_time = match("equal", 4, home="Alpha", away="Gamma")
    prior = match("prior", 1, home="Alpha", away="Gamma")
    rows = [prior, equal_time, target]
    available = {row.match_id: row.kickoff_utc + timedelta(hours=1) for row in rows}
    available["prior"] = target.kickoff_utc
    manifest = build_historical_eligibility_manifest(
        rows, dataset_cutoff=BASE + timedelta(days=50), available_at_by_match_id=available,
        availability_evidence_by_match_id={row.match_id: f"evidence:{row.match_id}" for row in rows},
        commercially_approved_match_ids={row.match_id for row in rows},
        team_id_by_name={"Alpha": "team-alpha", "Beta": "team-beta", "Gamma": "team-gamma"},
    )
    result = build_point_in_time_feature_assembly(
        rows, eligibility_manifest=manifest, target_match_ids=["target"]
    )
    assert result["feature_rows"][0]["features"]["home_team_overall"]["matches"] == 0


def test_unapproved_and_unresolved_rows_never_enter_feature_history():
    target = match("target", 4)
    approved = match("approved", 1, home="Alpha", away="Gamma")
    unapproved = match("unapproved", 2, home="Alpha", away="Gamma")
    rows = [approved, unapproved, target]
    manifest = build_historical_eligibility_manifest(
        rows, dataset_cutoff=BASE + timedelta(days=50),
        available_at_by_match_id={row.match_id: row.kickoff_utc + timedelta(hours=1) for row in rows},
        availability_evidence_by_match_id={row.match_id: f"evidence:{row.match_id}" for row in rows},
        commercially_approved_match_ids={"approved", "target"},
        team_id_by_name={"Alpha": "team-alpha", "Beta": "team-beta", "Gamma": "team-gamma"},
    )
    result = build_point_in_time_feature_assembly(
        rows, eligibility_manifest=manifest, target_match_ids=["target"]
    )
    assert result["feature_rows"][0]["source_match_count"] == 1
    assert result["feature_rows"][0]["features"]["home_team_overall"]["matches"] == 1


def test_missing_target_and_malformed_manifest_rejected():
    rows = [match("target", 4)]
    manifest = build_historical_eligibility_manifest(
        rows, dataset_cutoff=BASE + timedelta(days=50),
        available_at_by_match_id={"target": rows[0].kickoff_utc + timedelta(hours=1)},
        availability_evidence_by_match_id={"target": "evidence:target"},
        commercially_approved_match_ids={"target"},
        team_id_by_name={"Alpha": "team-alpha", "Beta": "team-beta"},
    )
    with pytest.raises(ValueError, match="unknown target"):
        build_point_in_time_feature_assembly(
            rows, eligibility_manifest=manifest, target_match_ids=["missing"]
        )
    bad = dict(manifest)
    bad["dataset_fingerprint"] = "not-a-sha256"
    with pytest.raises(ValueError, match="fingerprint"):
        build_point_in_time_feature_assembly(
            rows, eligibility_manifest=bad, target_match_ids=["target"]
        )


def test_feature_assembly_is_deterministic_and_target_outcomes_are_not_serialized():
    rows = [
        match("prior", 1, home="Alpha", away="Gamma", hg=3, ag=0),
        match("target", 3, hg=5, ag=4),
    ]
    first = build(rows, ["target"])
    changed_target_score = [
        rows[0],
        match("target", 3, hg=0, ag=0),
    ]
    second = build(changed_target_score, ["target"])
    assert first["assembly_fingerprint"] == second["assembly_fingerprint"]
    assert first["feature_rows"] == second["feature_rows"]
