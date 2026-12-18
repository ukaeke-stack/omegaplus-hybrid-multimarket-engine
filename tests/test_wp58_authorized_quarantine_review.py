from datetime import datetime, timezone

import pytest

from omegaplus_engine.markets.polling import ProviderPollingRegistry


NOW = datetime(2026, 12, 18, 9, 0, tzinfo=timezone.utc)


def quarantined_registry(tmp_path, *, authorizer=None):
    registry = ProviderPollingRegistry(
        tmp_path / "polling.sqlite", reviewer_authorizer=authorizer
    )
    allowed = frozenset({"feed"})
    registry.register("feed", 60, authorized_providers=allowed, now=NOW)
    token = registry.claim_due("feed", authorized_providers=allowed, now=NOW)
    registry.quarantine(
        "feed", lease_token=token, reason_code="invalid_snapshot",
        actor="scheduler", now=NOW,
    )
    return registry, allowed


def test_quarantine_cannot_be_cleared_without_authorizer(tmp_path):
    registry, allowed = quarantined_registry(tmp_path)
    with pytest.raises(PermissionError, match="authorized reviewer"):
        registry.clear_quarantine(
            "feed", reviewed_by="admin", reason="reviewed", now=NOW
        )
    restarted = ProviderPollingRegistry(tmp_path / "polling.sqlite")
    assert restarted.health("feed")["quarantined_at"] is not None
    assert restarted.claim_due("feed", authorized_providers=allowed, now=NOW) is None


def test_reviewer_authorizer_denies_unrecognized_identity(tmp_path):
    registry, _ = quarantined_registry(
        tmp_path, authorizer=lambda reviewer: reviewer == "trusted-reviewer"
    )
    with pytest.raises(PermissionError):
        registry.clear_quarantine(
            "feed", reviewed_by="forged-reviewer", reason="looks fine", now=NOW
        )
    assert registry.health("feed")["quarantined_at"] is not None


def test_authorized_reviewer_clears_quarantine_and_appends_audit(tmp_path):
    registry, allowed = quarantined_registry(
        tmp_path, authorizer=lambda reviewer: reviewer == "trusted-reviewer"
    )
    registry.clear_quarantine(
        "feed", reviewed_by="trusted-reviewer",
        reason="source timestamp mapping corrected", now=NOW,
    )
    restarted = ProviderPollingRegistry(
        tmp_path / "polling.sqlite",
        reviewer_authorizer=lambda reviewer: reviewer == "trusted-reviewer",
    )
    assert restarted.health("feed")["quarantined_at"] is None
    assert restarted.claim_due("feed", authorized_providers=allowed, now=NOW) is not None
    event = restarted.events("feed")[-1]
    assert event["event_type"] == "quarantine_cleared"
    assert event["actor"] == "trusted-reviewer"
    assert event["reason_code"] == "source timestamp mapping corrected"
