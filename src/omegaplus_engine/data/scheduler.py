"""Registry-gated recurring ingestion schedule planner.

This module creates due work in the durable ingestion ledger. It does not
perform provider I/O; a separately configured worker must use an approved
adapter and preserve provider-specific provenance and rate limits.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

from omegaplus_engine.data.ingestion_ledger import IngestionRun, ProviderIngestionLedger
from omegaplus_engine.data.source_registry import (
    load_source_registry,
    require_source_permission,
)


@dataclass(frozen=True, slots=True)
class ProviderSchedule:
    """Fixed-interval polling policy for one registered provider."""

    source_id: str
    interval_seconds: int
    minimum_interval_seconds: int
    max_attempts: int = 3

    def __post_init__(self) -> None:
        if not isinstance(self.source_id, str) or not self.source_id.strip():
            raise ValueError("source_id must be non-empty")
        for name in ("interval_seconds", "minimum_interval_seconds", "max_attempts"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError(f"{name} must be a positive integer")
        if self.interval_seconds < self.minimum_interval_seconds:
            raise ValueError("interval_seconds violates provider minimum polling interval")


def _utc(now: datetime) -> datetime:
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    return now.astimezone(timezone.utc)


def _window_start(now: datetime, interval_seconds: int) -> datetime:
    epoch = int(now.timestamp())
    return datetime.fromtimestamp(
        (epoch // interval_seconds) * interval_seconds, tz=timezone.utc
    )


def enqueue_due_provider_runs(
    registry_path: str | Path,
    schedules: Iterable[ProviderSchedule],
    ledger: ProviderIngestionLedger,
    *,
    now: datetime | None = None,
) -> tuple[IngestionRun, ...]:
    """Idempotently enqueue the current polling window for each enabled source.

    A scheduler may call this repeatedly (for example, from cron). The stable
    source/window idempotency key prevents duplicate runs within one window.
    Disabled sources are deliberately skipped. Unknown source IDs and
    permission/configuration errors fail closed.
    """
    moment = _utc(now or datetime.now(timezone.utc))
    registry = load_source_registry(registry_path)
    specs = tuple(schedules)
    ids = [spec.source_id for spec in specs]
    if len(ids) != len(set(ids)):
        raise ValueError("only one schedule may be configured per source")

    queued: list[IngestionRun] = []
    for spec in sorted(specs, key=lambda item: item.source_id):
        source = registry.get(spec.source_id)
        if source is None:
            raise ValueError(f"scheduled source is not registered: {spec.source_id}")
        if not source.enabled:
            continue
        require_source_permission(source, "acquisition")
        window = _window_start(moment, spec.interval_seconds)
        key = f"provider-poll:{spec.source_id}:{window.isoformat(timespec='seconds')}"
        queued.append(
            ledger.enqueue(
                spec.source_id,
                key,
                now=moment,
                max_attempts=spec.max_attempts,
            )
        )
    return tuple(queued)
