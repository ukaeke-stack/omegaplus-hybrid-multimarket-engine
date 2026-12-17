from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.data.scheduler_monitoring import SchedulerAlert, SchedulerAlertEventStore
from omegaplus_engine.data.alert_delivery import AlertDeliveryOutbox, AlertDeliveryWorker


NOW = datetime(2026, 12, 17, 9, 0, tzinfo=timezone.utc)


def _seed_alerts(path):
    store = SchedulerAlertEventStore(path)
    import hashlib
    alert = SchedulerAlert(
        "scheduler_stale", "critical", "Scheduler cycle telemetry is stale.",
        NOW.isoformat(), hashlib.sha256(b"stable-alert-key").hexdigest()
    )
    store.record(alert)
    return store


class FakeNotifier:
    def __init__(self):
        self.sent = []
        self.fail = False

    def send(self, *, idempotency_key, severity, message, rule):
        if self.fail:
            raise TimeoutError("private endpoint detail must not be persisted")
        self.sent.append((idempotency_key,severity,message,rule))


def test_enqueue_is_idempotent_and_worker_delivers_once(tmp_path):
    alerts = _seed_alerts(tmp_path / "alerts.db")
    outbox = AlertDeliveryOutbox(tmp_path / "delivery.db")
    assert outbox.enqueue_from_alert_store(alerts, now=NOW) == 1
    assert outbox.enqueue_from_alert_store(alerts, now=NOW) == 0
    notifier = FakeNotifier()
    worker = AlertDeliveryWorker(outbox, notifier)
    result = worker.run_once(now=NOW)
    assert result == {"claimed":1,"sent":1,"failed":0,"stale_lease":0}
    assert len(notifier.sent) == 1
    assert outbox.counts()["sent"] == 1
    alerts.close()
    outbox.close()


def test_failed_delivery_retries_with_backoff_and_stable_error_code(tmp_path):
    alerts = _seed_alerts(tmp_path / "alerts.db")
    outbox = AlertDeliveryOutbox(
        tmp_path / "delivery.db", base_backoff=timedelta(seconds=10),
        max_backoff=timedelta(minutes=1), max_attempts=3,
    )
    outbox.enqueue_from_alert_store(alerts, now=NOW)
    notifier = FakeNotifier()
    notifier.fail = True
    worker = AlertDeliveryWorker(outbox, notifier)
    assert worker.run_once(now=NOW)["failed"] == 1
    assert outbox.claim(now=NOW + timedelta(seconds=9)) == ()
    claim = outbox.claim(now=NOW + timedelta(seconds=10))
    assert len(claim) == 1 and claim[0].attempt == 2
    assert outbox.reject(claim[0], "timeout_error", now=NOW + timedelta(seconds=10))
    assert outbox.counts()["pending"] == 1
    alerts.close()
    outbox.close()


def test_expired_lease_fences_old_worker_acknowledgement(tmp_path):
    alerts = _seed_alerts(tmp_path / "alerts.db")
    outbox = AlertDeliveryOutbox(tmp_path / "delivery.db",
                                 lease_duration=timedelta(seconds=5))
    outbox.enqueue_from_alert_store(alerts, now=NOW)
    first = outbox.claim(now=NOW)[0]
    second = outbox.claim(now=NOW + timedelta(seconds=6))[0]
    assert first.lease_token != second.lease_token
    assert outbox.acknowledge(first, now=NOW + timedelta(seconds=6)) is False
    assert outbox.acknowledge(second, now=NOW + timedelta(seconds=6)) is True
    alerts.close()
    outbox.close()


def test_retry_limit_moves_delivery_to_dead_letter(tmp_path):
    alerts = _seed_alerts(tmp_path / "alerts.db")
    outbox = AlertDeliveryOutbox(tmp_path / "delivery.db", max_attempts=1)
    outbox.enqueue_from_alert_store(alerts, now=NOW)
    first = outbox.claim(now=NOW)[0]
    assert outbox.reject(first, "provider_unavailable", now=NOW) is True
    assert outbox.counts()["dead"] == 1
    alerts.close()
    outbox.close()


def test_worker_does_not_persist_exception_message(tmp_path):
    alerts = _seed_alerts(tmp_path / "alerts.db")
    outbox = AlertDeliveryOutbox(tmp_path / "delivery.db")
    outbox.enqueue_from_alert_store(alerts, now=NOW)
    notifier = FakeNotifier()
    notifier.fail = True
    AlertDeliveryWorker(outbox, notifier).run_once(now=NOW)
    with outbox._lock:
        row = outbox._db.execute("SELECT last_error_code FROM alert_delivery_outbox").fetchone()
    assert row["last_error_code"] == "timeouterror"
    alerts.close()
    outbox.close()


def test_invalid_configuration_and_error_codes_are_rejected(tmp_path):
    with pytest.raises(ValueError):
        AlertDeliveryOutbox(tmp_path / "bad.db", max_attempts=0)
    alerts = _seed_alerts(tmp_path / "alerts.db")
    outbox = AlertDeliveryOutbox(tmp_path / "delivery.db")
    outbox.enqueue_from_alert_store(alerts, now=NOW)
    item = outbox.claim(now=NOW)[0]
    with pytest.raises(ValueError):
        outbox.reject(item, "invalid\nsecret", now=NOW)
    alerts.close()
    outbox.close()
