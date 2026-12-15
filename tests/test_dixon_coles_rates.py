from datetime import datetime, timezone

import pytest

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.models.dixon_coles_rates import build_dixon_coles_rate_observations


KICKOFF = datetime(2025, 1, 1, 15, tzinfo=timezone.utc)
CUTOFF = datetime(2025, 2, 1, tzinfo=timezone.utc)


def feature_row():
    return {
        "target_match_id": "target-1",
        "target_kickoff_utc": "2025-01-01T15:00:00Z",
        "feature_version": "historical-pit-assembly-v1",
        "features": {
            "home_team_at_home": {"matches": 4, "goals_for_avg": 2.0, "goals_against_avg": 1.0},
            "away_team_away": {"matches": 3, "goals_for_avg": 1.0, "goals_against_avg": 2.0},
        },
        "provenance": {
            key: [{
                "match_id": f"{key}-prior",
                "available_at_utc": "2024-12-01T10:00:00Z",
                "availability_evidence_ref": "reviewed-evidence",
                "source_id": "provider-a",
                "source_url": "https://example.test/result",
                "licence_reference": "licence-ref",
            }]
            for key in ("home_team_at_home", "away_team_away")
        },
    }


def label():
    return MatchRecord(
        "target-1", KICKOFF, "League", "Home", "Away", 2, 1,
        "provider-a", datetime(2025, 1, 2, tzinfo=timezone.utc),
    )


def test_builds_expected_goals_from_venue_attack_and_defence():
    result = build_dixon_coles_rate_observations(
        [feature_row()], [label()], fit_cutoff_utc=CUTOFF
    )
    assert len(result) == 1
    assert result[0].home_expected_goals == pytest.approx(2.0)
    assert result[0].away_expected_goals == pytest.approx(1.0)
    assert (result[0].home_goals, result[0].away_goals) == (2, 1)


def test_rejects_feature_or_label_kickoff_mismatch():
    row = feature_row()
    row["target_kickoff_utc"] = "2025-01-01T16:00:00Z"
    with pytest.raises(ValueError, match="kickoff mismatch"):
        build_dixon_coles_rate_observations([row], [label()], fit_cutoff_utc=CUTOFF)


def test_rejects_missing_venue_history_without_fallback():
    row = feature_row()
    row["features"]["home_team_at_home"]["matches"] = 0
    with pytest.raises(ValueError, match="at least one"):
        build_dixon_coles_rate_observations([row], [label()], fit_cutoff_utc=CUTOFF)


def test_rejects_availability_at_or_after_target_kickoff():
    row = feature_row()
    row["provenance"]["home_team_at_home"][0]["available_at_utc"] = "2025-01-01T15:00:00Z"
    with pytest.raises(ValueError, match="unavailable"):
        build_dixon_coles_rate_observations([row], [label()], fit_cutoff_utc=CUTOFF)


def test_rejects_target_at_or_after_training_cutoff():
    with pytest.raises(ValueError, match="fit cutoff"):
        build_dixon_coles_rate_observations(
            [feature_row()], [label()], fit_cutoff_utc=KICKOFF
        )


def test_rejects_duplicate_or_missing_labels():
    with pytest.raises(ValueError, match="duplicate label"):
        build_dixon_coles_rate_observations(
            [feature_row()], [label(), label()], fit_cutoff_utc=CUTOFF
        )
    with pytest.raises(ValueError, match="missing verified target label"):
        build_dixon_coles_rate_observations(
            [feature_row()], [], fit_cutoff_utc=CUTOFF
        )
