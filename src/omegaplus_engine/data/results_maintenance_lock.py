"""Cross-process shared/exclusive maintenance locks for results DB operations.

Linux flock locks are advisory and process-scoped. Every OMEGAPLUS results
worker and migration path must use this same scheduler-derived lock path.
"""
from __future__ import annotations

from contextlib import contextmanager
from functools import wraps
import fcntl
import os
from pathlib import Path
from typing import Iterator


def maintenance_lock_path(scheduler_database: str | Path) -> Path:
    scheduler = Path(scheduler_database).expanduser().resolve()
    if str(scheduler_database) == ":memory:":
        raise ValueError("maintenance lock requires a file-backed scheduler database")
    return scheduler.with_name(scheduler.name + ".maintenance.lock")


@contextmanager
def results_maintenance_lock(
    scheduler_database: str | Path, *, exclusive: bool, blocking: bool = True
) -> Iterator[Path]:
    lock_path = maintenance_lock_path(scheduler_database)
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR, 0o600)
    try:
        operation = fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH
        if not blocking:
            operation |= fcntl.LOCK_NB
        fcntl.flock(fd, operation)
        yield lock_path
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


def shared_worker_operation(method):
    """Hold shared exclusion for the entire worker page operation."""
    @wraps(method)
    def wrapped(self, *args, **kwargs):
        with results_maintenance_lock(self.scheduler_database, exclusive=False):
            return method(self, *args, **kwargs)
    return wrapped


def exclusive_stage_operation(method):
    """Hold exclusive exclusion across source snapshot and staged migration."""
    @wraps(method)
    def wrapped(*args, **kwargs):
        scheduler = kwargs.get("scheduler_database")
        if scheduler is None:
            raise ValueError("scheduler_database is required for maintenance exclusion")
        with results_maintenance_lock(scheduler, exclusive=True):
            return method(*args, **kwargs)
    return wrapped


def exclusive_journal_operation(method):
    """Use the same exclusive lock recorded by the staging migration journal."""
    @wraps(method)
    def wrapped(*args, **kwargs):
        import json
        from pathlib import Path

        journal_path = kwargs.get("journal_path")
        if journal_path is None:
            raise ValueError("journal_path is required for maintenance exclusion")
        payload = json.loads(Path(journal_path).read_text(encoding="utf-8"))
        scheduler = payload.get("scheduler_database")
        if not scheduler:
            raise RuntimeError("activation journal has no scheduler database lock identity")
        with results_maintenance_lock(scheduler, exclusive=True):
            return method(*args, **kwargs)
    return wrapped
