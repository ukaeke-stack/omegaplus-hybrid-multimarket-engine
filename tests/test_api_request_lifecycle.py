from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.api.requests import (
    ForecastRequestRegistry,
    FixtureStateChanged,
    IdempotencyConflict,
)

UTC = timezone.utc
NOW = datetime(2026, 12, 14, 12, tzinfo=UTC)


@pytest.fixture
def registry():
    value = ForecastRequestRegistry()
    yield value
    value.close()


def _create(registry, **overrides):
    values = {
        "idempotency_key": "client-key-001",
        "match_id": "match-123",
        "market_ids": ["over_2_5"],
        "purpose": "research",
        "as_of_utc": NOW,
        "fixture_eligible": True,
        "created_at_utc": NOW,
    }
    values.update(overrides)
    return registry.create(**values)


def test_create_returns_queued_request_with_canonical_payload(registry):
    result = _create(registry)
    assert result.status == "queued"
    assert result.match_id == "match-123"
    assert result.market_ids == ("over_2_5",)
    assert result.purpose == "research"
    assert result.as_of_utc == "2026-12-14T12:00:00Z"
    assert registry.events(result.request_id)[0]["status"] == "queued"


def test_same_idempotency_key_and_payload_returns_original_request(registry):
    first = _create(registry)
    retry = _create(registry, created_at_utc=NOW + timedelta(minutes=1))
    assert retry.request_id == first.request_id
    assert retry.created_at_utc == first.created_at_utc
    assert len(registry.events(first.request_id)) == 1


@pytest.mark.parametrize("changed", [
    {"match_id": "match-456"},
    {"market_ids": ["both_teams_to_score"]},
    {"purpose": "serving"},
    {"as_of_utc": NOW + timedelta(minutes=1)},
])
def test_reusing_key_for_different_payload_conflicts(registry, changed):
    _create(registry)
    with pytest.raises(IdempotencyConflict):
        _create(registry, **changed)


def test_create_rejects_duplicate_markets_and_missing_idempotency_key(registry):
    with pytest.raises(ValueError, match="duplicates"):
        _create(registry, market_ids=["over_2_5", "over_2_5"])
    with pytest.raises(ValueError, match="idempotency_key"):
        _create(registry, idempotency_key=" ")


def test_create_rejects_non_research_purpose_and_ineligible_fixture(registry):
    with pytest.raises(ValueError, match="purpose must be research"):
        _create(registry, purpose="serving")
    with pytest.raises(FixtureStateChanged):
        _create(registry, fixture_eligible=False)


def test_request_lifecycle_happy_path_and_immutable_terminal_state(registry):
    request = _create(registry)
    running = registry.transition(
        request.request_id, "running",
        occurred_at_utc=NOW + timedelta(seconds=1), fixture_eligible=True,
    )
    assert running.status == "running"
    complete = registry.transition(
        request.request_id, "completed", occurred_at_utc=NOW + timedelta(seconds=2)
    )
    assert complete.status == "completed"
    with pytest.raises(ValueError, match="invalid request transition"):
        registry.transition(
            request.request_id, "running", occurred_at_utc=NOW + timedelta(seconds=3),
            fixture_eligible=True,
        )
    assert [event["status"] for event in registry.events(request.request_id)] == [
        "queued", "running", "completed"
    ]


def test_fixture_state_change_after_acceptance_prevents_execution(registry):
    request = _create(registry)
    with pytest.raises(FixtureStateChanged, match="changed after request acceptance"):
        registry.transition(
            request.request_id, "running",
            occurred_at_utc=NOW + timedelta(seconds=1), fixture_eligible=False,
        )
    assert registry.get(request.request_id).status == "queued"


@pytest.mark.parametrize("terminal", ["abstained", "failed", "cancelled"])
def test_non_success_terminal_states_require_reasons(registry, terminal):
    request = _create(registry)
    registry.transition(
        request.request_id, "running",
        occurred_at_utc=NOW + timedelta(seconds=1), fixture_eligible=True,
    )
    with pytest.raises(ValueError, match="structured reason"):
        registry.transition(
            request.request_id, terminal, occurred_at_utc=NOW + timedelta(seconds=2)
        )
    result = registry.transition(
        request.request_id, terminal, occurred_at_utc=NOW + timedelta(seconds=2),
        reason_code="INPUT_UNAVAILABLE", reason_message="Required data unavailable.",
    )
    assert result.status == terminal
    assert result.reason_code == "INPUT_UNAVAILABLE"


def test_terminal_request_cannot_be_rewritten_or_cancelled_again(registry):
    request = _create(registry)
    registry.transition(
        request.request_id, "cancelled", occurred_at_utc=NOW + timedelta(seconds=1),
        reason_code="USER_CANCELLED", reason_message="Cancelled by requester.",
    )
    with pytest.raises(ValueError, match="invalid request transition"):
        registry.transition(
            request.request_id, "failed", occurred_at_utc=NOW + timedelta(seconds=2),
            reason_code="ERROR", reason_message="Late failure.",
        )


def test_transition_requires_monotonic_timestamps_and_known_request(registry):
    request = _create(registry)
    with pytest.raises(ValueError, match="non-decreasing"):
        registry.transition(
            request.request_id, "running",
            occurred_at_utc=NOW - timedelta(seconds=1), fixture_eligible=True,
        )
    with pytest.raises(KeyError, match="unknown request_id"):
        registry.get("missing-request")


def test_running_request_cannot_skip_fixture_eligibility_check(registry):
    request = _create(registry)
    with pytest.raises(FixtureStateChanged):
        registry.transition(
            request.request_id, "running", occurred_at_utc=NOW + timedelta(seconds=1)
        )
