from datetime import date, datetime, timedelta, timezone

import pytest

from omegaplus_engine.data.schema_v2 import CanonicalMatchV2
from omegaplus_engine.validation.walk_forward import build_v2_walk_forward_inputs


UTC = timezone.utc


def record(match_id, day, *, licence="CC0", precision="timestamp", retrieved_at=None):
    kickoff = datetime(2025, 8, day, 15, tzinfo=UTC) if precision == "timestamp" else None
    return CanonicalMatchV2(
        match_id=match_id,
        competition_id="league-1",
        competition_name="Example League",
        country="Example",
        season="2025",
        round=None,
        match_date=date(2025, 8, day),
        kickoff_utc=kickoff,
        date_precision=precision,
        home_team=f"Home {match_id}",
        away_team=f"Away {match_id}",
        home_goals=2,
        away_goals=1,
        source="provider-a",
        retrieved_at_utc=retrieved_at or (
            kickoff + timedelta(hours=2) if kickoff else datetime(2026, 1, 1, tzinfo=UTC)
        ),
        upstream_source="provider",
        upstream_source_url="https://example.org/match",
        upstream_licence=licence,
    )


def test_adapter_pairs_only_licence_approved_feature_examples_with_outcomes():
    rows = [
        record("approved-old", 1),
        record("unapproved", 5, licence="Restricted"),
        record("approved-target", 10),
        record("date-only", 11, precision="date"),
    ]

    result = build_v2_walk_forward_inputs(
        rows,
        approved_training_licences=["cc0"],
    )

    feature_ids = [item.match_id for item in result.feature_dataset.examples]
    outcome_ids = [item.match_id for item in result.outcomes]
    assert feature_ids == ["approved-old", "approved-target"]
    assert outcome_ids == feature_ids
    assert result.outcomes[1].result_available_at_utc == (
        datetime(2025, 8, 10, 17, tzinfo=UTC)
    )
    assert result.feature_dataset.licence_excluded == 1
    assert result.feature_dataset.date_only_excluded == 1


def test_adapter_fails_closed_when_no_licence_is_approved():
    result = build_v2_walk_forward_inputs(
        [record("restricted", 1, licence="Restricted")],
        approved_training_licences=[],
    )
    assert result.feature_dataset.examples == ()
    assert result.outcomes == ()


def test_adapter_rejects_target_result_timestamp_before_kickoff():
    kickoff = datetime(2025, 8, 1, 15, tzinfo=UTC)
    rows = [record("bad-target", 1, retrieved_at=kickoff - timedelta(minutes=1))]
    with pytest.raises(ValueError, match="available before kickoff"):
        build_v2_walk_forward_inputs(
            rows,
            approved_training_licences=["CC0"],
        )
