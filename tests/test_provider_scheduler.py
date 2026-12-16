from datetime import datetime, timezone
import json

import pytest

from omegaplus_engine.data.ingestion_ledger import ProviderIngestionLedger
from omegaplus_engine.data.scheduler import (
    ProviderSchedule,
    enqueue_due_provider_runs,
)


def _registry(path, *, enabled=True):
    path.write_text(json.dumps([
        {
            "source_id": "approved-feed",
            "provider_name": "Example Feed",
            "source_type": "official_api",
            "enabled": enabled,
            "training_approved": False,
            "commercial_approved": False,
        },
        {
            "source_id": "disabled-feed",
            "provider_name": "Disabled Feed",
            "source_type": "licensed_feed",
            "enabled": False,
            "training_approved": False,
            "commercial_approved": False,
        },
    ]), encoding="utf-8")
    return path


def test_scheduler_enqueues_one_stable_run_per_provider_window(tmp_path):
    registry = _registry(tmp_path / "sources.json")
    now = datetime(2026, 12, 16, 10, 7, tzinfo=timezone.utc)
    schedule = ProviderSchedule("approved-feed", 900, 300)

    with ProviderIngestionLedger(tmp_path / "runs.sqlite") as ledger:
        first = enqueue_due_provider_runs(registry, [schedule], ledger, now=now)
        second = enqueue_due_provider_runs(registry, [schedule], ledger, now=now)

        assert len(first) == len(second) == 1
        assert first[0].run_id == second[0].run_id
        assert first[0].idempotency_key == (
            "provider-poll:approved-feed:2026-12-16T10:00:00+00:00"
        )


def test_scheduler_skips_disabled_sources(tmp_path):
    registry = _registry(tmp_path / "sources.json")
    with ProviderIngestionLedger(tmp_path / "runs.sqlite") as ledger:
        runs = enqueue_due_provider_runs(
            registry,
            [ProviderSchedule("disabled-feed", 900, 300)],
            ledger,
            now=datetime(2026, 12, 16, 10, 7, tzinfo=timezone.utc),
        )
    assert runs == ()


def test_scheduler_rejects_unregistered_source(tmp_path):
    registry = _registry(tmp_path / "sources.json")
    with ProviderIngestionLedger(tmp_path / "runs.sqlite") as ledger:
        with pytest.raises(ValueError, match="not registered"):
            enqueue_due_provider_runs(
                registry,
                [ProviderSchedule("missing-feed", 900, 300)],
                ledger,
                now=datetime(2026, 12, 16, 10, 7, tzinfo=timezone.utc),
            )


def test_schedule_rejects_polling_faster_than_provider_minimum():
    with pytest.raises(ValueError, match="minimum polling interval"):
        ProviderSchedule("approved-feed", 60, 300)


def test_scheduler_rejects_naive_clock_and_duplicate_source_schedules(tmp_path):
    registry = _registry(tmp_path / "sources.json")
    with ProviderIngestionLedger(tmp_path / "runs.sqlite") as ledger:
        with pytest.raises(ValueError, match="timezone-aware"):
            enqueue_due_provider_runs(
                registry,
                [ProviderSchedule("approved-feed", 900, 300)],
                ledger,
                now=datetime(2026, 12, 16, 10, 7),
            )
        with pytest.raises(ValueError, match="one schedule"):
            enqueue_due_provider_runs(
                registry,
                [
                    ProviderSchedule("approved-feed", 900, 300),
                    ProviderSchedule("approved-feed", 1800, 600),
                ],
                ledger,
                now=datetime(2026, 12, 16, 10, 7, tzinfo=timezone.utc),
            )
