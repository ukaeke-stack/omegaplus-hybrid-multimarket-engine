"""SQLite lease and idempotency primitives for a future shadow scheduler.

This module does not start threads, poll providers, invoke models, or schedule
itself. A separate supervised worker must call these primitives. SQLite
provides local single-database coordination only; use a distributed lease
service before running multiple hosts.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import threading
from typing import Any


def _utc(value: datetime, field: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc)


def _iso(value: datetime) -> str:
    return _utc(value, "timestamp").isoformat().replace("+00:00", "Z")


def _required(value: str, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be non-empty")
    return value.strip()


class LeaseLostError(PermissionError):
    """Raised when a worker's fencing token no longer owns a live lease."""


class ShadowScheduleLeaseStore:
    """Fenced singleton lease and durable run-slot ledger.

    Lease tokens increase monotonically whenever an expired lease is replaced.
    A worker holding an old token cannot renew, release, or commit a run slot.
    SQLite transactions serialize contenders sharing this database file.
    """

    def __init__(self, database: str | Path = ":memory:") -> None:
        self._db = sqlite3.connect(str(database), check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        self._db.executescript("""
            CREATE TABLE IF NOT EXISTS shadow_scheduler_leases (
                scheduler_id TEXT PRIMARY KEY,
                owner_id TEXT NOT NULL,
                fencing_token INTEGER NOT NULL CHECK(fencing_token > 0),
                acquired_at_utc TEXT NOT NULL,
                expires_at_utc TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS shadow_scheduler_run_slots (
                scheduler_id TEXT NOT NULL,
                slot_key TEXT NOT NULL,
                run_id TEXT NOT NULL,
                fencing_token INTEGER NOT NULL,
                input_sha256 TEXT NOT NULL,
                recorded_at_utc TEXT NOT NULL,
                PRIMARY KEY (scheduler_id, slot_key),
                UNIQUE (scheduler_id, run_id)
            );
            CREATE TRIGGER IF NOT EXISTS shadow_scheduler_run_slots_no_update
              BEFORE UPDATE ON shadow_scheduler_run_slots
              BEGIN SELECT RAISE(ABORT, 'scheduler run slots are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS shadow_scheduler_run_slots_no_delete
              BEFORE DELETE ON shadow_scheduler_run_slots
              BEGIN SELECT RAISE(ABORT, 'scheduler run slots are append-only'); END;
        """)

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def acquire(self, scheduler_id: str, owner_id: str, *, now_utc: datetime,
                lease_ttl: timedelta) -> dict[str, Any] | None:
        scheduler = _required(scheduler_id, "scheduler_id")
        owner = _required(owner_id, "owner_id")
        now = _utc(now_utc, "now_utc")
        if not isinstance(lease_ttl, timedelta) or lease_ttl <= timedelta(0):
            raise ValueError("lease_ttl must be positive")
        expires = now + lease_ttl
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                row = self._db.execute(
                    "SELECT * FROM shadow_scheduler_leases WHERE scheduler_id=?", (scheduler,)
                ).fetchone()
                if row is not None and datetime.fromisoformat(
                    row["expires_at_utc"].replace("Z", "+00:00")
                ) > now:
                    self._db.execute("COMMIT")
                    return None
                token = int(row["fencing_token"]) + 1 if row else 1
                if row is None:
                    self._db.execute(
                        "INSERT INTO shadow_scheduler_leases VALUES (?,?,?,?,?)",
                        (scheduler, owner, token, _iso(now), _iso(expires)),
                    )
                else:
                    self._db.execute(
                        """UPDATE shadow_scheduler_leases
                           SET owner_id=?,fencing_token=?,acquired_at_utc=?,expires_at_utc=?
                           WHERE scheduler_id=?""",
                        (owner, token, _iso(now), _iso(expires), scheduler),
                    )
                self._db.execute("COMMIT")
                return {"scheduler_id": scheduler, "owner_id": owner,
                        "fencing_token": token, "acquired_at_utc": _iso(now),
                        "expires_at_utc": _iso(expires)}
            except Exception:
                if self._db.in_transaction:
                    self._db.execute("ROLLBACK")
                raise

    def renew(self, scheduler_id: str, owner_id: str, fencing_token: int, *,
              now_utc: datetime, lease_ttl: timedelta) -> dict[str, Any]:
        scheduler, owner = _required(scheduler_id, "scheduler_id"), _required(owner_id, "owner_id")
        now = _utc(now_utc, "now_utc")
        if isinstance(fencing_token, bool) or not isinstance(fencing_token, int) or fencing_token < 1:
            raise ValueError("fencing_token must be a positive integer")
        if not isinstance(lease_ttl, timedelta) or lease_ttl <= timedelta(0):
            raise ValueError("lease_ttl must be positive")
        expires = now + lease_ttl
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                row = self._db.execute(
                    "SELECT * FROM shadow_scheduler_leases WHERE scheduler_id=?", (scheduler,)
                ).fetchone()
                if (row is None or row["owner_id"] != owner
                        or row["fencing_token"] != fencing_token
                        or datetime.fromisoformat(row["expires_at_utc"].replace("Z", "+00:00")) <= now):
                    raise LeaseLostError("lease is expired, replaced, or owned by another worker")
                self._db.execute(
                    "UPDATE shadow_scheduler_leases SET expires_at_utc=? WHERE scheduler_id=?",
                    (_iso(expires), scheduler),
                )
                self._db.execute("COMMIT")
                return {"scheduler_id": scheduler, "owner_id": owner,
                        "fencing_token": fencing_token, "expires_at_utc": _iso(expires)}
            except Exception:
                if self._db.in_transaction:
                    self._db.execute("ROLLBACK")
                raise

    def release(self, scheduler_id: str, owner_id: str, fencing_token: int, *,
                now_utc: datetime) -> None:
        scheduler, owner = _required(scheduler_id, "scheduler_id"), _required(owner_id, "owner_id")
        now = _utc(now_utc, "now_utc")
        if isinstance(fencing_token, bool) or not isinstance(fencing_token, int) or fencing_token < 1:
            raise ValueError("fencing_token must be a positive integer")
        with self._lock:
            # A single conditional UPDATE closes the read/replace race: an old
            # owner cannot expire a lease acquired by a newer fencing token.
            cursor = self._db.execute(
                """UPDATE shadow_scheduler_leases
                   SET fencing_token=fencing_token+1,expires_at_utc=?
                   WHERE scheduler_id=? AND owner_id=? AND fencing_token=? AND expires_at_utc>?""",
                (_iso(now), scheduler, owner, fencing_token, _iso(now)),
            )
            if cursor.rowcount != 1:
                raise LeaseLostError("only the current unexpired lease holder may release")

    def record_run_slot(self, scheduler_id: str, owner_id: str, fencing_token: int, *,
                        slot_key: str, run_id: str, input_fingerprint: str,
                        now_utc: datetime) -> dict[str, Any]:
        scheduler, owner = _required(scheduler_id, "scheduler_id"), _required(owner_id, "owner_id")
        slot, run = _required(slot_key, "slot_key"), _required(run_id, "run_id")
        if isinstance(fencing_token, bool) or not isinstance(fencing_token, int) or fencing_token < 1:
            raise ValueError("fencing_token must be a positive integer")
        now = _utc(now_utc, "now_utc")
        if (not isinstance(input_fingerprint, str) or len(input_fingerprint) != 64
                or any(ch not in "0123456789abcdef" for ch in input_fingerprint)):
            raise ValueError("input_fingerprint must be a lowercase SHA-256 digest")
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                lease = self._db.execute(
                    "SELECT * FROM shadow_scheduler_leases WHERE scheduler_id=?", (scheduler,)
                ).fetchone()
                if (lease is None or lease["owner_id"] != owner
                        or lease["fencing_token"] != fencing_token
                        or datetime.fromisoformat(lease["expires_at_utc"].replace("Z", "+00:00")) <= now):
                    raise LeaseLostError("valid current lease required to commit a scheduler run slot")
                existing = self._db.execute(
                    "SELECT * FROM shadow_scheduler_run_slots WHERE scheduler_id=? AND slot_key=?",
                    (scheduler, slot),
                ).fetchone()
                if existing is not None:
                    if existing["input_sha256"] != input_fingerprint:
                        raise ValueError("run slot already exists with different input fingerprint")
                    self._db.execute("COMMIT")
                    return dict(existing)
                self._db.execute(
                    "INSERT INTO shadow_scheduler_run_slots VALUES (?,?,?,?,?,?)",
                    (scheduler, slot, run, fencing_token, input_fingerprint, _iso(now)),
                )
                self._db.execute("COMMIT")
                return {"scheduler_id": scheduler, "slot_key": slot, "run_id": run,
                        "fencing_token": fencing_token, "input_sha256": input_fingerprint,
                        "recorded_at_utc": _iso(now)}
            except Exception:
                if self._db.in_transaction:
                    self._db.execute("ROLLBACK")
                raise

    def get_run_slot(self, scheduler_id: str, slot_key: str) -> dict[str, Any]:
        scheduler, slot = _required(scheduler_id, "scheduler_id"), _required(slot_key, "slot_key")
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM shadow_scheduler_run_slots WHERE scheduler_id=? AND slot_key=?",
                (scheduler, slot),
            ).fetchone()
        if row is None:
            raise KeyError(f"unknown scheduler run slot: {slot}")
        return dict(row)
