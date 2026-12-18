from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.markets.polling import ProviderPollingRegistry


NOW = datetime(2026, 12, 18, 6, 0, tzinfo=timezone.utc)
ALLOWED = frozenset({"licensed-feed"})


def test_unallowlisted_provider_cannot_be_registered_or_claimed(tmp_path):
    registry = ProviderPollingRegistry(tmp_path / "polling.sqlite")
    with pytest.raises(PermissionError):
        registry.register("unknown", 60, authorized_providers=ALLOWED, now=NOW)
    assert not registry.claim_due("unknown", authorized_providers=ALLOWED, now=NOW)


def test_claim_is_durable_and_prevents_overlapping_poll(tmp_path):
    path = tmp_path / "polling.sqlite"
    registry = ProviderPollingRegistry(path, lease_seconds=30)
    registry.register("licensed-feed", 60, authorized_providers=ALLOWED, now=NOW)
    assert registry.claim_due("licensed-feed", authorized_providers=ALLOWED, now=NOW)
    reopened = ProviderPollingRegistry(path, lease_seconds=30)
    assert reopened.claim_due(
        "licensed-feed", authorized_providers=ALLOWED, now=NOW + timedelta(seconds=5)
    ) is None
    assert reopened.claim_due(
        "licensed-feed", authorized_providers=ALLOWED, now=NOW + timedelta(seconds=31)
    )


def test_poll_success_resets_failures_and_schedules_next_interval(tmp_path):
    registry = ProviderPollingRegistry(tmp_path / "polling.sqlite")
    registry.register("licensed-feed", 60, authorized_providers=ALLOWED, now=NOW)
    token = registry.claim_due("licensed-feed", authorized_providers=ALLOWED, now=NOW)
    assert token
    registry.finish("licensed-feed", lease_token=token, success=False, now=NOW, error_code="timeout")
    assert registry.health("licensed-feed")["consecutive_failures"] == 1
    success_time = NOW + timedelta(seconds=120)
    token = registry.claim_due("licensed-feed", authorized_providers=ALLOWED, now=success_time)
    assert token
    registry.finish("licensed-feed", lease_token=token, success=True, now=success_time)
    health = registry.health("licensed-feed")
    assert health["consecutive_failures"] == 0
    assert health["last_error"] is None
    assert health["last_success_at"] == success_time.isoformat()
    assert health["next_poll_at"] == (success_time + timedelta(seconds=60)).isoformat()


def test_failure_uses_bounded_exponential_backoff(tmp_path):
    registry = ProviderPollingRegistry(
        tmp_path / "polling.sqlite", maximum_backoff_seconds=180
    )
    registry.register("licensed-feed", 60, authorized_providers=ALLOWED, now=NOW)
    token = registry.claim_due("licensed-feed", authorized_providers=ALLOWED, now=NOW)
    assert token
    registry.finish("licensed-feed", lease_token=token, success=False, now=NOW, error_code="network")
    health = registry.health("licensed-feed")
    assert health["consecutive_failures"] == 1
    assert health["next_poll_at"] == (NOW + timedelta(seconds=120)).isoformat()
    second_poll = NOW + timedelta(seconds=120)
    token = registry.claim_due("licensed-feed", authorized_providers=ALLOWED, now=second_poll)
    assert token
    registry.finish("licensed-feed", lease_token=token, success=False, now=second_poll, error_code="network")
    assert registry.health("licensed-feed")["next_poll_at"] == (
        second_poll + timedelta(seconds=180)
    ).isoformat()


def test_naive_timestamps_are_rejected(tmp_path):
    registry = ProviderPollingRegistry(tmp_path / "polling.sqlite")
    with pytest.raises(ValueError, match="timezone-aware"):
        registry.register("licensed-feed", 60, authorized_providers=ALLOWED,
                          now=datetime(2026, 12, 18))


def test_cannot_record_result_without_a_live_lease(tmp_path):
    registry = ProviderPollingRegistry(tmp_path / "polling.sqlite")
    registry.register("licensed-feed", 60, authorized_providers=ALLOWED, now=NOW)
    with pytest.raises(RuntimeError, match="lease"):
        registry.finish("licensed-feed", lease_token="invalid", success=True, now=NOW)


def test_expired_worker_cannot_complete_reclaimed_lease(tmp_path):
    registry = ProviderPollingRegistry(tmp_path / "polling.sqlite", lease_seconds=10)
    registry.register("licensed-feed", 60, authorized_providers=ALLOWED, now=NOW)
    stale = registry.claim_due("licensed-feed", authorized_providers=ALLOWED, now=NOW)
    current = registry.claim_due("licensed-feed", authorized_providers=ALLOWED,
                                 now=NOW + timedelta(seconds=11))
    assert stale and current and stale != current
    with pytest.raises(RuntimeError, match="lease"):
        registry.finish("licensed-feed", lease_token=stale, success=True,
                        now=NOW + timedelta(seconds=12))
    registry.finish("licensed-feed", lease_token=current, success=True,
                    now=NOW + timedelta(seconds=12))


def test_live_lease_can_be_renewed_and_persists_across_registry_instances(tmp_path):
    path = tmp_path / "polling.sqlite"
    registry = ProviderPollingRegistry(path, lease_seconds=10)
    registry.register("licensed-feed", 60, authorized_providers=ALLOWED, now=NOW)
    token = registry.claim_due("licensed-feed", authorized_providers=ALLOWED, now=NOW)
    assert token
    renewed_until = registry.renew(
        "licensed-feed", lease_token=token, now=NOW + timedelta(seconds=8)
    )
    reopened = ProviderPollingRegistry(path, lease_seconds=10)
    assert reopened.claim_due(
        "licensed-feed", authorized_providers=ALLOWED,
        now=NOW + timedelta(seconds=15),
    ) is None
    assert reopened.claim_due(
        "licensed-feed", authorized_providers=ALLOWED,
        now=renewed_until + timedelta(seconds=1),
    )


def test_expired_lease_cannot_be_renewed(tmp_path):
    registry = ProviderPollingRegistry(tmp_path / "polling.sqlite", lease_seconds=10)
    registry.register("licensed-feed", 60, authorized_providers=ALLOWED, now=NOW)
    token = registry.claim_due("licensed-feed", authorized_providers=ALLOWED, now=NOW)
    assert token
    with pytest.raises(RuntimeError, match="lease"):
        registry.renew(
            "licensed-feed", lease_token=token, now=NOW + timedelta(seconds=11)
        )


def test_wrong_worker_cannot_renew_another_workers_lease(tmp_path):
    registry = ProviderPollingRegistry(tmp_path / "polling.sqlite", lease_seconds=10)
    registry.register("licensed-feed", 60, authorized_providers=ALLOWED, now=NOW)
    token = registry.claim_due("licensed-feed", authorized_providers=ALLOWED, now=NOW)
    assert token
    with pytest.raises(RuntimeError, match="lease"):
        registry.renew("licensed-feed", lease_token="not-the-token", now=NOW)



def test_quarantine_blocks_polling_until_explicit_reviewed_recovery(tmp_path):
    registry = ProviderPollingRegistry(
        tmp_path / "polling.sqlite",
        reviewer_authorizer=lambda reviewer: reviewer == "admin-review",
    )
    registry.register("provider-a", 60, authorized_providers=frozenset({"provider-a"}), now=NOW)
    token = registry.claim_due("provider-a", authorized_providers=frozenset({"provider-a"}), now=NOW)
    registry.quarantine(
        "provider-a", lease_token=token, reason_code="stale_timestamp",
        actor="scheduler", now=NOW,
    )
    assert registry.health("provider-a")["quarantine_reason"] == "stale_timestamp"
    assert registry.claim_due(
        "provider-a", authorized_providers=frozenset({"provider-a"}), now=NOW
    ) is None
    assert registry.events("provider-a")[0]["event_type"] == "quarantined"
    registry.clear_quarantine(
        "provider-a", reviewed_by="admin-review", reason="provider timestamp mapping fixed",
        now=NOW,
    )
    assert registry.claim_due(
        "provider-a", authorized_providers=frozenset({"provider-a"}), now=NOW
    ) is not None
    assert [event["event_type"] for event in registry.events("provider-a")] == [
        "quarantined", "quarantine_cleared"
    ]


def test_quarantine_cannot_be_cleared_without_reviewer_reason(tmp_path):
    registry = ProviderPollingRegistry(tmp_path / "polling.sqlite")
    registry.register("provider-a", 60, authorized_providers=frozenset({"provider-a"}), now=NOW)
    token = registry.claim_due("provider-a", authorized_providers=frozenset({"provider-a"}), now=NOW)
    registry.quarantine(
        "provider-a", lease_token=token, reason_code="invalid_timestamp",
        actor="scheduler", now=NOW,
    )
    with pytest.raises(ValueError):
        registry.clear_quarantine(
            "provider-a", reviewed_by="", reason="",
            now=NOW,
        )



def test_quarantine_and_event_history_survive_process_restart(tmp_path):
    path = tmp_path / "polling.sqlite"
    first_process = ProviderPollingRegistry(path, lease_seconds=10)
    first_process.register("licensed-feed", 60, authorized_providers=ALLOWED, now=NOW)
    token = first_process.claim_due("licensed-feed", authorized_providers=ALLOWED, now=NOW)
    assert token
    first_process.quarantine(
        "licensed-feed", lease_token=token, reason_code="rights_review_required",
        actor="runtime", now=NOW,
    )

    restarted_process = ProviderPollingRegistry(path, lease_seconds=10)
    assert restarted_process.health("licensed-feed")["quarantined_at"] == NOW.isoformat()
    assert restarted_process.claim_due(
        "licensed-feed", authorized_providers=ALLOWED, now=NOW + timedelta(days=1)
    ) is None
    assert restarted_process.events("licensed-feed")[0]["reason_code"] == "rights_review_required"


def test_restart_recovers_expired_lease_without_reusing_old_token(tmp_path):
    path = tmp_path / "polling.sqlite"
    first_process = ProviderPollingRegistry(path, lease_seconds=10)
    first_process.register("licensed-feed", 60, authorized_providers=ALLOWED, now=NOW)
    old_token = first_process.claim_due("licensed-feed", authorized_providers=ALLOWED, now=NOW)
    assert old_token

    restarted_process = ProviderPollingRegistry(path, lease_seconds=10)
    new_token = restarted_process.claim_due(
        "licensed-feed", authorized_providers=ALLOWED, now=NOW + timedelta(seconds=11)
    )
    assert new_token and new_token != old_token
    with pytest.raises(RuntimeError, match="lease"):
        restarted_process.finish(
            "licensed-feed", lease_token=old_token, success=True,
            now=NOW + timedelta(seconds=12),
        )
    restarted_process.finish(
        "licensed-feed", lease_token=new_token, success=True,
        now=NOW + timedelta(seconds=12),
    )



def test_retryable_poll_outcomes_are_recorded_append_only(tmp_path):
    registry = ProviderPollingRegistry(tmp_path / "polling.sqlite")
    registry.register("licensed-feed", 60, authorized_providers=ALLOWED, now=NOW)
    first = registry.claim_due("licensed-feed", authorized_providers=ALLOWED, now=NOW)
    assert first
    registry.finish(
        "licensed-feed", lease_token=first, success=False, now=NOW,
        error_code="TimeoutError", actor="scheduled-worker",
    )
    retry_at = NOW + timedelta(seconds=120)
    second = registry.claim_due(
        "licensed-feed", authorized_providers=ALLOWED, now=retry_at
    )
    assert second
    registry.finish(
        "licensed-feed", lease_token=second, success=True, now=retry_at,
        actor="scheduled-worker",
    )

    events = registry.events("licensed-feed")
    assert [event["event_type"] for event in events] == [
        "poll_failed", "poll_succeeded"
    ]
    assert [event["reason_code"] for event in events] == [
        "TimeoutError", "ok"
    ]
    assert all(event["actor"] == "scheduled-worker" for event in events)


def test_poll_outcome_event_history_cannot_be_rewritten(tmp_path):
    import sqlite3

    registry = ProviderPollingRegistry(tmp_path / "polling.sqlite")
    registry.register("licensed-feed", 60, authorized_providers=ALLOWED, now=NOW)
    token = registry.claim_due("licensed-feed", authorized_providers=ALLOWED, now=NOW)
    assert token
    registry.finish(
        "licensed-feed", lease_token=token, success=False, now=NOW,
        error_code="ConnectionError",
    )
    with sqlite3.connect(registry.path) as db:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            db.execute(
                "UPDATE provider_poll_events SET reason_code='hidden' WHERE provider_id=?",
                ("licensed-feed",),
            )
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            db.execute(
                "DELETE FROM provider_poll_events WHERE provider_id=?",
                ("licensed-feed",),
            )


def test_poll_outcome_requires_a_nonempty_audit_actor(tmp_path):
    registry = ProviderPollingRegistry(tmp_path / "polling.sqlite")
    registry.register("licensed-feed", 60, authorized_providers=ALLOWED, now=NOW)
    token = registry.claim_due("licensed-feed", authorized_providers=ALLOWED, now=NOW)
    assert token
    with pytest.raises(ValueError, match="actor"):
        registry.finish(
            "licensed-feed", lease_token=token, success=False, now=NOW,
            error_code="TimeoutError", actor=" ",
        )
