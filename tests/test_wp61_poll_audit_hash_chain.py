from datetime import datetime, timezone
import sqlite3

from omegaplus_engine.markets.polling import ProviderPollingRegistry


NOW = datetime(2026, 12, 18, 11, 0, tzinfo=timezone.utc)


def build_registry(tmp_path):
    registry = ProviderPollingRegistry(
        tmp_path / "polling.sqlite",
        reviewer_authorizer=lambda reviewer: reviewer == "reviewer",
    )
    allowed = frozenset({"feed"})
    registry.register("feed", 60, authorized_providers=allowed, now=NOW)
    return registry, allowed


def test_poll_audit_events_form_valid_hash_chain(tmp_path):
    registry, allowed = build_registry(tmp_path)
    token = registry.claim_due("feed", authorized_providers=allowed, now=NOW)
    registry.finish("feed", lease_token=token, success=True, now=NOW)
    assert registry.verify_event_chain() is True

    token = registry.claim_due(
        "feed", authorized_providers=allowed,
        now=NOW.replace(minute=1, second=1),
    )
    registry.quarantine(
        "feed", lease_token=token, reason_code="invalid_snapshot",
        actor="scheduler", now=NOW.replace(minute=1, second=1),
    )
    assert registry.verify_event_chain() is True
    events = registry.events("feed")
    assert events[1]["previous_hash"] == events[0]["event_hash"]
    assert len(events[1]["event_hash"]) == 64


def test_poll_audit_chain_detects_event_field_tampering(tmp_path):
    registry, allowed = build_registry(tmp_path)
    token = registry.claim_due("feed", authorized_providers=allowed, now=NOW)
    registry.finish("feed", lease_token=token, success=True, now=NOW)
    assert registry.verify_event_chain() is True

    # Simulate direct database tampering that bypasses application APIs.
    with sqlite3.connect(tmp_path / "polling.sqlite") as db:
        db.execute("DROP TRIGGER provider_poll_events_no_update")
        db.execute(
            "UPDATE provider_poll_events SET reason_code='rewritten' WHERE event_id=1"
        )
    assert registry.verify_event_chain() is False


def test_legacy_poll_events_are_backfilled_on_registry_upgrade(tmp_path):
    database = tmp_path / "legacy.sqlite"
    with sqlite3.connect(database) as db:
        db.execute("""
            CREATE TABLE provider_poll_events (
                event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                provider_id TEXT NOT NULL,
                event_type TEXT NOT NULL,
                reason_code TEXT NOT NULL,
                actor TEXT NOT NULL,
                occurred_at TEXT NOT NULL
            )
        """)
        db.execute("""
            INSERT INTO provider_poll_events
                (provider_id, event_type, reason_code, actor, occurred_at)
            VALUES ('feed', 'poll_failed', 'http_503', 'scheduler', ?)
        """, (NOW.isoformat(),))

    registry = ProviderPollingRegistry(database)
    assert registry.verify_event_chain() is True
    event = registry.events("feed")[0]
    assert event["previous_hash"] == ""
    assert len(event["event_hash"]) == 64
