from datetime import datetime, timezone

import pytest

from omegaplus_engine.markets.polling import ProviderPollingRegistry


NOW = datetime(2026, 12, 18, 9, 0, tzinfo=timezone.utc)


def active_registry(tmp_path):
    registry = ProviderPollingRegistry(tmp_path / "polling.sqlite")
    allowed = frozenset({"feed"})
    registry.register("feed", 60, authorized_providers=allowed, now=NOW)
    token = registry.claim_due("feed", authorized_providers=allowed, now=NOW)
    return registry, token


@pytest.mark.parametrize(
    ("actor", "reason_code"),
    [
        ("x" * 121, "bad_payload"),
        ("scheduler", "y" * 121),
        (None, "bad_payload"),
        ("scheduler", None),
        ("   ", "bad_payload"),
    ],
)
def test_quarantine_rejects_invalid_or_oversized_audit_fields(
    tmp_path, actor, reason_code
):
    registry, token = active_registry(tmp_path)
    with pytest.raises(ValueError):
        registry.quarantine(
            "feed", lease_token=token, reason_code=reason_code,
            actor=actor, now=NOW,
        )
    assert registry.health("feed")["quarantined_at"] is None
    assert registry.events("feed") == []


def test_quarantine_normalizes_audit_fields_without_truncation(tmp_path):
    registry, token = active_registry(tmp_path)
    registry.quarantine(
        "feed", lease_token=token, reason_code="  invalid_snapshot  ",
        actor="  scheduler  ", now=NOW,
    )
    event = registry.events("feed")[-1]
    assert event["reason_code"] == "invalid_snapshot"
    assert event["actor"] == "scheduler"


@pytest.mark.parametrize("actor", ["a" * 121, None, "  "])
def test_finish_rejects_invalid_actor_before_releasing_lease(tmp_path, actor):
    registry, token = active_registry(tmp_path)
    with pytest.raises(ValueError):
        registry.finish(
            "feed", lease_token=token, success=True, actor=actor, now=NOW
        )
    assert registry.owns_active_lease("feed", lease_token=token, now=NOW)
    assert registry.events("feed") == []


def test_finish_rejects_oversized_error_code_without_truncation(tmp_path):
    registry, token = active_registry(tmp_path)
    with pytest.raises(ValueError, match="error_code must be at most 120 characters"):
        registry.finish(
            "feed", lease_token=token, success=False,
            error_code="e" * 121, now=NOW,
        )
    assert registry.owns_active_lease("feed", lease_token=token, now=NOW)
    assert registry.events("feed") == []
