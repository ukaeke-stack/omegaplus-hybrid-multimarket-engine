from datetime import datetime, timedelta, timezone
import hashlib

import pytest

from omegaplus_engine.validation.schedule_leases import ShadowScheduleLeaseStore


T0 = datetime(2026, 12, 18, 8, 0, tzinfo=timezone.utc)
TTL = timedelta(seconds=30)
FINGERPRINT = hashlib.sha256(b"fixture-plan").hexdigest()


def test_only_one_worker_acquires_active_scheduler_lease():
    store = ShadowScheduleLeaseStore()
    first = store.acquire("over25", "worker-a", now_utc=T0, lease_ttl=TTL)
    second = store.acquire("over25", "worker-b", now_utc=T0, lease_ttl=TTL)
    assert first["fencing_token"] == 1
    assert second is None


def test_expired_lease_replacement_increments_fencing_token():
    store = ShadowScheduleLeaseStore()
    first = store.acquire("over25", "worker-a", now_utc=T0, lease_ttl=TTL)
    second = store.acquire("over25", "worker-b", now_utc=T0 + TTL, lease_ttl=TTL)
    assert second["fencing_token"] == first["fencing_token"] + 1
    assert second["owner_id"] == "worker-b"


def test_stale_worker_cannot_renew_release_or_commit_slot():
    store = ShadowScheduleLeaseStore()
    first = store.acquire("over25", "worker-a", now_utc=T0, lease_ttl=TTL)
    store.acquire("over25", "worker-b", now_utc=T0 + TTL, lease_ttl=TTL)
    later = T0 + TTL + timedelta(seconds=1)
    with pytest.raises(PermissionError):
        store.renew("over25", "worker-a", first["fencing_token"], now_utc=later, lease_ttl=TTL)
    with pytest.raises(PermissionError):
        store.release("over25", "worker-a", first["fencing_token"], now_utc=later)
    with pytest.raises(PermissionError):
        store.record_run_slot("over25", "worker-a", first["fencing_token"],
                              slot_key="2026-12-18T08:00Z", run_id="run-a",
                              input_fingerprint=FINGERPRINT, now_utc=later)


def test_lease_renewal_extends_expiry_and_requires_current_token():
    store = ShadowScheduleLeaseStore()
    lease = store.acquire("over25", "worker-a", now_utc=T0, lease_ttl=TTL)
    renewed = store.renew("over25", "worker-a", lease["fencing_token"],
                          now_utc=T0 + timedelta(seconds=10), lease_ttl=TTL)
    assert renewed["expires_at_utc"] == (T0 + timedelta(seconds=40)).isoformat().replace("+00:00", "Z")


def test_run_slot_is_idempotent_for_same_inputs_and_rejects_conflicts():
    store = ShadowScheduleLeaseStore()
    lease = store.acquire("over25", "worker-a", now_utc=T0, lease_ttl=TTL)
    args = dict(scheduler_id="over25", owner_id="worker-a",
                fencing_token=lease["fencing_token"], slot_key="2026-12-18T08:00Z",
                run_id="run-1", input_fingerprint=FINGERPRINT, now_utc=T0)
    first = store.record_run_slot(**args)
    replay = store.record_run_slot(**args)
    assert first == replay
    with pytest.raises(ValueError, match="different input fingerprint"):
        store.record_run_slot(**{**args, "input_fingerprint": hashlib.sha256(b"other").hexdigest()})


def test_run_slot_requires_live_lease_and_valid_fingerprint():
    store = ShadowScheduleLeaseStore()
    lease = store.acquire("over25", "worker-a", now_utc=T0, lease_ttl=TTL)
    args = dict(scheduler_id="over25", owner_id="worker-a",
                fencing_token=lease["fencing_token"], slot_key="slot", run_id="run",
                input_fingerprint="x" * 64, now_utc=T0)
    with pytest.raises(ValueError, match="lowercase SHA-256"):
        store.record_run_slot(**args)
    with pytest.raises(PermissionError):
        store.record_run_slot(**{**args, "input_fingerprint": FINGERPRINT,
                                 "now_utc": T0 + TTL})


def test_lease_and_run_slot_survive_database_reopen(tmp_path):
    path = tmp_path / "scheduler.sqlite"
    store = ShadowScheduleLeaseStore(path)
    lease = store.acquire("over25", "worker-a", now_utc=T0, lease_ttl=TTL)
    slot = store.record_run_slot(
        "over25", "worker-a", lease["fencing_token"], slot_key="slot-1",
        run_id="run-1", input_fingerprint=FINGERPRINT, now_utc=T0,
    )
    store.close()
    reopened = ShadowScheduleLeaseStore(path)
    assert reopened.get_run_slot("over25", "slot-1") == slot



def test_release_invalidates_old_token_even_if_clock_moves_backwards():
    store = ShadowScheduleLeaseStore()
    lease = store.acquire("over25", "worker-a", now_utc=T0, lease_ttl=TTL)
    released_at = T0 + timedelta(seconds=10)
    store.release("over25", "worker-a", lease["fencing_token"], now_utc=released_at)
    with pytest.raises(PermissionError):
        store.record_run_slot(
            "over25", "worker-a", lease["fencing_token"], slot_key="late-slot",
            run_id="stale-run", input_fingerprint=FINGERPRINT,
            now_utc=T0 + timedelta(seconds=5),
        )


def test_run_slot_rejects_boolean_fencing_token():
    store = ShadowScheduleLeaseStore()
    lease = store.acquire("over25", "worker-a", now_utc=T0, lease_ttl=TTL)
    with pytest.raises(ValueError, match="positive integer"):
        store.record_run_slot(
            "over25", "worker-a", True, slot_key="slot", run_id="run",
            input_fingerprint=FINGERPRINT, now_utc=T0,
        )
