from datetime import datetime, timezone
import sqlite3

import pytest

from omegaplus_engine.markets.polling import ProviderPollingRegistry


NOW = datetime(2026, 12, 18, 10, 0, tzinfo=timezone.utc)


def test_quarantine_recovery_refuses_inconsistent_retained_lease(tmp_path):
    database = tmp_path / "polling.sqlite"
    registry = ProviderPollingRegistry(
        database, reviewer_authorizer=lambda reviewer: reviewer == "reviewer-1"
    )
    allowed = frozenset({"feed"})
    registry.register("feed", 60, authorized_providers=allowed, now=NOW)
    token = registry.claim_due("feed", authorized_providers=allowed, now=NOW)
    registry.quarantine(
        "feed", lease_token=token, reason_code="invalid_snapshot",
        actor="scheduler", now=NOW,
    )
    prior_events = registry.events("feed")

    # Simulate inconsistent persisted state: quarantine normally releases both.
    with sqlite3.connect(database) as db:
        db.execute(
            "UPDATE provider_poll_state SET lease_until=?, lease_token=? WHERE provider_id=?",
            ("2026-12-18T10:02:00+00:00", "orphaned-worker-token", "feed"),
        )

    with pytest.raises(RuntimeError, match="still has an active lease"):
        registry.clear_quarantine(
            "feed", reviewed_by="reviewer-1", reason="review complete", now=NOW
        )

    health = registry.health("feed")
    assert health["quarantined_at"] is not None
    assert health["quarantine_reason"] == "invalid_snapshot"
    assert health["lease_token"] == "orphaned-worker-token"
    assert registry.events("feed") == prior_events


def test_quarantine_recovery_clears_state_and_appends_review_event(tmp_path):
    registry = ProviderPollingRegistry(
        tmp_path / "polling.sqlite",
        reviewer_authorizer=lambda reviewer: reviewer == "reviewer-1",
    )
    allowed = frozenset({"feed"})
    registry.register("feed", 60, authorized_providers=allowed, now=NOW)
    token = registry.claim_due("feed", authorized_providers=allowed, now=NOW)
    registry.quarantine(
        "feed", lease_token=token, reason_code="invalid_snapshot",
        actor="scheduler", now=NOW,
    )

    registry.clear_quarantine(
        "feed", reviewed_by="reviewer-1", reason="source corrected", now=NOW
    )

    health = registry.health("feed")
    assert health["quarantined_at"] is None
    assert health["quarantine_reason"] is None
    assert health["lease_until"] is None
    assert health["lease_token"] is None
    event = registry.events("feed")[-1]
    assert event["event_type"] == "quarantine_cleared"
    assert event["actor"] == "reviewer-1"
    assert event["reason_code"] == "source corrected"
