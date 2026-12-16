from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.strategy.operational_safety import (
    OperatingMode,
    PublicationContext,
    evaluate_publication,
)

UTC = timezone.utc
NOW = datetime(2026, 12, 16, 10, 0, tzinfo=UTC)


def valid_context(**changes):
    context = PublicationContext(
        mode=OperatingMode.SERVING,
        fixture_status="scheduled",
        kickoff_at_utc=NOW + timedelta(hours=2),
        evaluated_at_utc=NOW,
        source_observed_at_utc=NOW - timedelta(minutes=2),
        maximum_source_age=timedelta(minutes=10),
        expected_artifact_fingerprint="sha256:" + "a" * 64,
        active_artifact_fingerprint="sha256:" + "a" * 64,
        approved_for_serving=True,
        monitoring_healthy=True,
        dependencies_healthy=True,
    )
    return replace(context, **changes)


def test_valid_serving_context_is_allowed():
    decision = evaluate_publication(valid_context())
    assert decision.allowed is True
    assert decision.reason_codes == ()


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"mode": OperatingMode.RESEARCH}, "OPERATING_MODE_NOT_SERVING"),
        ({"mode": OperatingMode.SHADOW}, "OPERATING_MODE_NOT_SERVING"),
        ({"mode": OperatingMode.APPROVED}, "OPERATING_MODE_NOT_SERVING"),
        ({"mode": OperatingMode.DISABLED}, "OPERATING_MODE_NOT_SERVING"),
        ({"fixture_status": "postponed"}, "FIXTURE_NOT_SCHEDULED"),
        ({"fixture_status": "completed"}, "FIXTURE_NOT_SCHEDULED"),
        ({"evaluated_at_utc": NOW + timedelta(hours=2)}, "FIXTURE_ALREADY_STARTED"),
        ({"source_observed_at_utc": NOW - timedelta(hours=1)}, "SOURCE_DATA_STALE"),
        ({"source_observed_at_utc": NOW + timedelta(seconds=1)}, "SOURCE_TIMESTAMP_IN_FUTURE"),
        ({"active_artifact_fingerprint": "sha256:" + "b" * 64}, "ARTIFACT_FINGERPRINT_MISMATCH"),
        ({"approved_for_serving": False}, "SERVING_APPROVAL_MISSING"),
        ({"shadow_only": True}, "SHADOW_ARTIFACT_CANNOT_PUBLISH"),
        ({"monitoring_healthy": False}, "MONITORING_UNHEALTHY"),
        ({"dependencies_healthy": False}, "DEPENDENCY_UNHEALTHY"),
        ({"maximum_source_age": timedelta(0)}, "SOURCE_FRESHNESS_POLICY_INVALID"),
    ],
)
def test_unsafe_contexts_fail_closed(changes, reason):
    decision = evaluate_publication(valid_context(**changes))
    assert decision.allowed is False
    assert reason in decision.reason_codes


def test_multiple_failures_are_reported_together():
    decision = evaluate_publication(valid_context(
        mode=OperatingMode.SHADOW,
        fixture_status="postponed",
        monitoring_healthy=False,
        dependencies_healthy=False,
    ))
    assert decision.allowed is False
    assert decision.reason_codes == (
        "OPERATING_MODE_NOT_SERVING",
        "FIXTURE_NOT_SCHEDULED",
        "MONITORING_UNHEALTHY",
        "DEPENDENCY_UNHEALTHY",
    )


@pytest.mark.parametrize("field", ["kickoff_at_utc", "evaluated_at_utc", "source_observed_at_utc"])
def test_naive_timestamps_are_rejected(field):
    context = valid_context(**{field: NOW.replace(tzinfo=None)})
    with pytest.raises(ValueError, match="timezone-aware"):
        evaluate_publication(context)


def test_unrecognized_operating_mode_fails_closed():
    context = valid_context(mode="serving")
    decision = evaluate_publication(context)
    assert decision.allowed is False
    assert decision.reason_codes == ("OPERATING_MODE_UNKNOWN",)


def test_wrong_context_type_is_rejected():
    with pytest.raises(TypeError, match="PublicationContext"):
        evaluate_publication({})



def test_publication_callback_is_never_invoked_when_gate_blocks():
    from omegaplus_engine.strategy.operational_safety import publish_forecast_if_eligible

    calls = []
    result = publish_forecast_if_eligible(
        valid_context(mode=OperatingMode.SHADOW),
        {"prediction": "test"},
        lambda forecast: calls.append(forecast),
    )
    assert result["status"] == "publication_blocked"
    assert result["published"] is False
    assert "OPERATING_MODE_NOT_SERVING" in result["reason_codes"]
    assert calls == []


def test_publication_callback_runs_once_only_after_all_checks_pass():
    from omegaplus_engine.strategy.operational_safety import publish_forecast_if_eligible

    calls = []
    payload = {"fixture_id": "fixture-1", "prediction": {"over_2_5": 0.71}}
    result = publish_forecast_if_eligible(
        valid_context(),
        payload,
        lambda forecast: calls.append(forecast) or {"receipt": "accepted"},
    )
    assert calls == [payload]
    assert result == {
        "status": "publication_submitted",
        "published": True,
        "reason_codes": (),
        "publication_result": {"receipt": "accepted"},
    }


def test_publication_wrapper_requires_callable_publisher():
    from omegaplus_engine.strategy.operational_safety import publish_forecast_if_eligible

    with pytest.raises(TypeError, match="publisher must be callable"):
        publish_forecast_if_eligible(valid_context(), {}, None)


def test_publication_wrapper_does_not_swallow_publisher_failure():
    from omegaplus_engine.strategy.operational_safety import publish_forecast_if_eligible

    def fail(_):
        raise RuntimeError("publication backend unavailable")

    with pytest.raises(RuntimeError, match="backend unavailable"):
        publish_forecast_if_eligible(valid_context(), {}, fail)


@pytest.mark.parametrize(
    "forecast",
    [
        {"status": "shadow_forecast_not_production"},
        {"status": "paired_shadow_forecast_not_production"},
        {"status": "research_forecast_not_validated"},
        {"production_eligible": False},
        {"deployment_authorized": False},
        {"promotion_eligible": False},
    ],
)
def test_non_production_forecast_envelopes_never_reach_publisher(forecast):
    from omegaplus_engine.strategy.operational_safety import publish_forecast_if_eligible

    calls = []
    result = publish_forecast_if_eligible(
        valid_context(),
        forecast,
        lambda payload: calls.append(payload),
    )
    assert result["status"] == "publication_blocked"
    assert result["published"] is False
    assert result["reason_codes"] == ("FORECAST_MARKED_NON_PRODUCTION",)
    assert calls == []


def test_shadow_runtime_envelope_is_blocked_even_with_serving_context():
    from omegaplus_engine.strategy.operational_safety import publish_forecast_if_eligible

    shadow_envelope = {
        "status": "shadow_forecast_not_production",
        "production_eligible": False,
        "deployment_authorized": False,
        "forecast": {"prediction": {"over_2_5_probability": 0.71}},
    }
    calls = []
    result = publish_forecast_if_eligible(
        valid_context(),
        shadow_envelope,
        lambda payload: calls.append(payload),
    )
    assert result["status"] == "publication_blocked"
    assert "FORECAST_MARKED_NON_PRODUCTION" in result["reason_codes"]
    assert calls == []


def test_safe_neutral_forecast_envelope_still_reaches_publisher():
    from omegaplus_engine.strategy.operational_safety import publish_forecast_if_eligible

    payload = {
        "fixture_id": "fixture-1",
        "prediction": {"over_2_5_probability": 0.71},
    }
    calls = []
    result = publish_forecast_if_eligible(
        valid_context(),
        payload,
        lambda value: calls.append(value) or {"receipt": "test-only"},
    )
    assert result["published"] is True
    assert calls == [payload]
