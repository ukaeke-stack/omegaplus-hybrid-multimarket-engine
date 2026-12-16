import json
from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.data.capture_orchestration import CapturedHttpResponse
from omegaplus_engine.data.observation_ledger import ObservationLedger
from omegaplus_engine.data.scheduled_capture import ScheduledCaptureWorker


NOW = datetime(2026, 12, 16, 8, 0, tzinfo=timezone.utc)


def config_file(tmp_path, **overrides):
    job = {
        "job_id": "daily-fixtures",
        "provider": "licensed-feed",
        "endpoint": "https://feed.example/v1/fixtures",
        "purpose": "fixtures",
        "allowed_hosts": ["feed.example"],
        "approval_reference": "agreement-review-7",
        "rights_review_reference": "rights-review-7",
        "valid_from_utc": "2020-01-01T00:00:00Z",
        "valid_until_utc": "2099-01-01T00:00:00Z",
        "interval_seconds": 3600,
        "retry_base_seconds": 120,
        "retry_max_seconds": 600,
    }
    job.update(overrides)
    path = tmp_path / "jobs.json"
    path.write_text(json.dumps({"jobs": [job]}), encoding="utf-8")
    return path


def worker(tmp_path, monkeypatch, *, fail=False):
    class FakeProvider:
        provider_name = "licensed-feed"
        allowed_hosts = frozenset({"feed.example"})

        def __init__(self, *args, **kwargs):
            pass

        def fetch(self, request):
            if fail:
                raise RuntimeError("network failure")
            return CapturedHttpResponse(200, {"Content-Type": "application/json"}, b'{"matches":[]}')

    monkeypatch.setattr(
        "omegaplus_engine.data.scheduled_capture.UrllibCaptureProvider", FakeProvider
    )
    config = config_file(tmp_path)
    return ScheduledCaptureWorker(
        config_path=config,
        state_path=tmp_path / "scheduler.sqlite",
        observation_ledger_path=tmp_path / "observations.sqlite",
    )


def test_scheduler_captures_due_job_and_persists_next_run(tmp_path, monkeypatch):
    service = worker(tmp_path, monkeypatch)
    result = service.run_due(now=NOW)

    assert result["jobs_checked"] == 1
    assert result["succeeded"] == 1
    assert result["outcomes"][0]["status"] == "captured"
    assert result["outcomes"][0]["observation_id"] == 1

    retry = service.run_due(now=NOW + timedelta(minutes=30))
    assert retry["due"] == 0
    assert retry["outcomes"][0]["status"] == "not_due"

    ledger = ObservationLedger(tmp_path / "observations.sqlite")
    observation = ledger.get_observation(1)
    assert observation["source_name"] == "licensed-feed"
    assert observation["approval_reference"] == "agreement-review-7"


def test_scheduler_failure_uses_bounded_exponential_retry(tmp_path, monkeypatch):
    service = worker(tmp_path, monkeypatch, fail=True)
    result = service.run_due(now=NOW)

    assert result["failed"] == 1
    assert result["outcomes"][0]["retry_at_utc"] == (NOW + timedelta(seconds=120)).isoformat()

    early = service.run_due(now=NOW + timedelta(seconds=119))
    assert early["outcomes"][0]["status"] == "not_due"

    later = service.run_due(now=NOW + timedelta(seconds=120))
    assert later["outcomes"][0]["consecutive_failures"] == 2
    assert later["outcomes"][0]["retry_at_utc"] == (NOW + timedelta(seconds=360)).isoformat()


def test_scheduler_rejects_duplicate_job_ids(tmp_path):
    path = config_file(tmp_path)
    document = json.loads(path.read_text())
    document["jobs"].append(document["jobs"][0])
    path.write_text(json.dumps(document))
    with pytest.raises(ValueError, match="job_id values must be unique"):
        ScheduledCaptureWorker(
            config_path=path, state_path=tmp_path / "state.sqlite",
            observation_ledger_path=tmp_path / "ledger.sqlite",
        )


def test_scheduler_rejects_short_poll_intervals_and_invalid_token_env(tmp_path):
    path = config_file(tmp_path, interval_seconds=5)
    with pytest.raises(ValueError, match="interval_seconds"):
        ScheduledCaptureWorker(
            config_path=path, state_path=tmp_path / "state.sqlite",
            observation_ledger_path=tmp_path / "ledger.sqlite",
        )
    path = config_file(tmp_path, bearer_token_env="not-a-valid-env-name")
    with pytest.raises(ValueError, match="bearer_token_env"):
        ScheduledCaptureWorker(
            config_path=path, state_path=tmp_path / "state.sqlite",
            observation_ledger_path=tmp_path / "ledger.sqlite",
        )


def test_scheduler_rejects_naive_clock(tmp_path, monkeypatch):
    service = worker(tmp_path, monkeypatch)
    with pytest.raises(ValueError, match="timezone-aware"):
        service.run_due(now=datetime(2026, 12, 16, 8, 0))
