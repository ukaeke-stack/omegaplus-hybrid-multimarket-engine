from datetime import datetime, timedelta, timezone
import pytest

from omegaplus_engine.features.point_in_time_sources import (
    PointInTimeObservation, select_point_in_time_observations,
)

UTC = timezone.utc
CUTOFF = datetime(2025, 3, 1, 12, tzinfo=UTC)


def obs(oid="o1", **overrides):
    values = {
        "observation_id": oid, "target_match_id": "match-1",
        "domain": "team_statistics", "feature_key": "shots_on_target",
        "scope_type": "team", "scope_id": "team-a", "value": 0,
        "observed_at": CUTOFF-timedelta(hours=2),
        "available_at": CUTOFF-timedelta(hours=1),
        "source_id": "provider-a", "source_url": "https://provider.test/data",
        "licence_reference": "contract-v1",
        "availability_evidence_ref": "evidence://capture/123",
        "commercial_use_status": "commercial_approved",
    }
    values.update(overrides)
    return PointInTimeObservation(**values)


def select(rows, **kwargs):
    return select_point_in_time_observations(
        rows, target_match_id="match-1", prediction_at=CUTOFF, **kwargs
    )


def test_selects_only_pre_cutoff_commercially_approved_observations():
    eligible = obs()
    assert select([eligible])[0]["value"] == 0
    assert select([obs("unknown", commercial_use_status="unknown")]) == []
    assert select([obs("restricted", commercial_use_status="restricted")]) == []


def test_excludes_same_time_future_and_wrong_match_observations():
    same_time = obs("same", available_at=CUTOFF)
    future = obs("future", observed_at=CUTOFF+timedelta(seconds=1),
                 available_at=CUTOFF+timedelta(minutes=1))
    other_match = obs("other", target_match_id="different-match")
    assert select([same_time, future, other_match]) == []


def test_missing_and_zero_are_distinct():
    zero = obs("zero", value=0)
    missing = obs("missing", value=None)
    result = select([zero, missing])
    assert [row["value"] for row in result] == [None, 0]


def test_staleness_filter_uses_availability_time():
    old = obs("old", available_at=CUTOFF-timedelta(days=3),
              observed_at=CUTOFF-timedelta(days=4))
    fresh = obs("fresh")
    result = select([old, fresh], max_age=timedelta(days=1))
    assert [row["observation_id"] for row in result] == ["fresh"]


def test_rejects_bad_temporal_order_and_nonfinite_values():
    with pytest.raises(ValueError, match="cannot precede"):
        obs(observed_at=CUTOFF, available_at=CUTOFF-timedelta(seconds=1))
    with pytest.raises(ValueError, match="finite JSON scalar"):
        obs(value=float("nan"))


def test_requires_evidence_and_permission_metadata():
    with pytest.raises(ValueError, match="availability_evidence_ref"):
        obs(availability_evidence_ref="")
    with pytest.raises(ValueError, match="commercial_use_status"):
        obs(commercial_use_status="maybe")


def test_duplicate_ids_are_rejected():
    row = obs()
    with pytest.raises(ValueError, match="duplicate observation_id"):
        select([row, row])


def test_restricted_override_cannot_bypass_rights_gate():
    with pytest.raises(ValueError, match="cannot be selected"):
        select([obs()], include_restricted=True)


def test_domain_scope_and_timezone_are_validated():
    with pytest.raises(ValueError, match="unsupported domain"):
        obs(domain="unapproved_feed")
    with pytest.raises(ValueError, match="timezone-aware"):
        obs(available_at=datetime(2025, 3, 1, 11))
