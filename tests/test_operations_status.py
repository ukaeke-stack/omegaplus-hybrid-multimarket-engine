from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.operations.status import (
    StatusObservation,
    render_status_observation,
)


NOW = datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc)


def observation(**overrides):
    values = {
        "source": "fixture-worker-heartbeat",
        "scope": {"sport_id": "football", "worker_id": "fixtures-eu-1"},
        "status": "healthy",
        "observed_at_utc": NOW - timedelta(seconds=30),
        "freshness_seconds": 60,
        "evidence_ref": "worker-heartbeat:evt-123",
    }
    values.update(overrides)
    return StatusObservation(**values)


def test_fresh_healthy_observation_requires_and_preserves_evidence():
    result = render_status_observation(observation(), now_utc=NOW)
    assert result["status"] == "healthy"
    assert result["reported_status"] == "healthy"
    assert result["freshness_state"] == "fresh"
    assert result["evidence_ref"] == "worker-heartbeat:evt-123"
    assert result["scope"] == {"sport_id": "football", "worker_id": "fixtures-eu-1"}


def test_telemetry_observation_becomes_stale_only_after_threshold():
    current = observation(observed_at_utc=NOW - timedelta(seconds=60))
    old = observation(observed_at_utc=NOW - timedelta(seconds=61))
    assert render_status_observation(current, now_utc=NOW)["status"] == "healthy"
    stale = render_status_observation(old, now_utc=NOW)
    assert stale["status"] == "stale"
    assert stale["reported_status"] == "healthy"
    assert stale["freshness_state"] == "stale"
    assert stale["age_seconds"] == 61


@pytest.mark.parametrize("status", ["not_configured", "not_connected", "disabled", "blocked",
                                    "unknown", "telemetry_unavailable"])
def test_non_telemetry_states_are_not_relabelled_as_stale(status):
    result = render_status_observation(
        observation(status=status, evidence_ref=None,
                    observed_at_utc=NOW - timedelta(days=10)),
        now_utc=NOW,
    )
    assert result["status"] == status
    assert result["freshness_state"] == "not_applicable"


@pytest.mark.parametrize("status", ["healthy", "degraded", "failed"])
def test_runtime_health_claims_require_evidence_reference(status):
    with pytest.raises(ValueError, match="require evidence_ref"):
        observation(status=status, evidence_ref=None)


@pytest.mark.parametrize("timestamp", [
    datetime(2026, 12, 23, 11, 59),
    datetime(2026, 12, 23, 11, 59, tzinfo=timezone(timedelta(hours=1))),
])
def test_timestamp_must_be_timezone_aware_and_normalizes_to_utc(timestamp):
    if timestamp.tzinfo is None:
        with pytest.raises(ValueError, match="timezone-aware"):
            observation(observed_at_utc=timestamp)
    else:
        result = render_status_observation(
            observation(observed_at_utc=timestamp), now_utc=NOW
        )
        assert result["observed_at_utc"].endswith("Z")


def test_future_observation_beyond_clock_skew_is_rejected():
    with pytest.raises(ValueError, match="too far in the future"):
        render_status_observation(
            observation(observed_at_utc=NOW + timedelta(seconds=61)),
            now_utc=NOW,
        )


@pytest.mark.parametrize("freshness", [0, -1, True, 1.5, "60"])
def test_freshness_threshold_must_be_positive_integer(freshness):
    with pytest.raises(ValueError, match="positive integer"):
        observation(freshness_seconds=freshness)


@pytest.mark.parametrize("scope", [{}, {"sport_id": ""}, {"sport_id": "football", "worker": None}])
def test_scope_must_be_non_empty_and_string_typed(scope):
    with pytest.raises(ValueError, match="scope"):
        observation(scope=scope)


def test_unsupported_status_is_rejected():
    with pytest.raises(ValueError, match="unsupported operational status"):
        observation(status="probably_healthy")


def test_observation_timestamp_is_emitted_in_utc():
    local = datetime(2026, 12, 23, 13, 0, tzinfo=timezone(timedelta(hours=1)))
    result = render_status_observation(
        observation(observed_at_utc=local), now_utc=NOW
    )
    assert result["observed_at_utc"] == "2026-12-23T12:00:00Z"


@pytest.mark.parametrize("status", [None, [], {}, 7])
def test_status_must_be_a_string_before_membership_validation(status):
    with pytest.raises(ValueError, match="unsupported operational status"):
        observation(status=status)


def test_scope_is_snapshotted_and_immutable():
    original = {"sport_id": "football", "worker_id": "fixtures-eu-1"}
    item = observation(scope=original)
    original["sport_id"] = "basketball"
    assert item.scope["sport_id"] == "football"
    with pytest.raises(TypeError):
        item.scope["sport_id"] = "basketball"


def test_rendered_scope_is_independent_of_observation_scope():
    item = observation()
    rendered = render_status_observation(item, now_utc=NOW)
    rendered["scope"]["sport_id"] = "basketball"
    assert item.scope["sport_id"] == "football"


@pytest.mark.parametrize("value", [None, {}, "not-an-observation"])
def test_render_rejects_non_observation_input(value):
    with pytest.raises(TypeError, match="StatusObservation"):
        render_status_observation(value, now_utc=NOW)
