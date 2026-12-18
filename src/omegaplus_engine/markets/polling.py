"""Durable, allowlist-gated provider polling leases and health state."""
from __future__ import annotations

from contextlib import closing
from datetime import datetime, timedelta, timezone
import sqlite3
import secrets
from pathlib import Path


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("polling timestamps must be timezone-aware")
    return value.astimezone(timezone.utc)


class ProviderPollingRegistry:
    """Single-host durable scheduler; leases prevent overlapping local polls."""

    def __init__(self, database_path: str | Path, *, lease_seconds: int = 120,
                 maximum_backoff_seconds: int = 3600) -> None:
        if str(database_path) == ":memory:":
            raise ValueError("durable file-backed SQLite storage is required")
        if (isinstance(lease_seconds, bool) or not isinstance(lease_seconds, int)
                or isinstance(maximum_backoff_seconds, bool)
                or not isinstance(maximum_backoff_seconds, int)
                or lease_seconds < 1 or maximum_backoff_seconds < 1):
            raise ValueError("lease and backoff limits must be positive integers")
        self.path = str(database_path)
        self.lease_seconds = lease_seconds
        self.maximum_backoff_seconds = maximum_backoff_seconds
        with closing(self._connect()) as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS provider_poll_state (
                    provider_id TEXT PRIMARY KEY,
                    interval_seconds INTEGER NOT NULL CHECK(interval_seconds > 0),
                    next_poll_at TEXT NOT NULL,
                    lease_until TEXT,
                    lease_token TEXT,
                    consecutive_failures INTEGER NOT NULL DEFAULT 0,
                    last_attempt_at TEXT,
                    last_success_at TEXT,
                    last_error TEXT,
                    updated_at TEXT NOT NULL
                )
            """)

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA synchronous=FULL")
        return db

    def register(self, provider_id: str, interval_seconds: int, *,
                 authorized_providers: frozenset[str], now: datetime) -> None:
        if not isinstance(provider_id, str) or not provider_id.strip():
            raise ValueError("provider_id must be non-empty")
        if provider_id not in authorized_providers:
            raise PermissionError("provider is not in the explicit allowlist")
        if (isinstance(interval_seconds, bool) or not isinstance(interval_seconds, int)
                or interval_seconds < 1):
            raise ValueError("interval_seconds must be a positive integer")
        stamp = _utc(now).isoformat()
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("""
                INSERT INTO provider_poll_state
                    (provider_id, interval_seconds, next_poll_at, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(provider_id) DO UPDATE SET
                    interval_seconds=excluded.interval_seconds,
                    updated_at=excluded.updated_at
            """, (provider_id, interval_seconds, stamp, stamp))
            db.commit()

    def claim_due(self, provider_id: str, *, authorized_providers: frozenset[str],
                  now: datetime) -> str | None:
        if provider_id not in authorized_providers:
            return None
        current = _utc(now)
        stamp = current.isoformat()
        lease_until = (current + timedelta(seconds=self.lease_seconds)).isoformat()
        lease_token = secrets.token_urlsafe(24)
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT next_poll_at, lease_until FROM provider_poll_state WHERE provider_id=?",
                (provider_id,),
            ).fetchone()
            if row is None or row["next_poll_at"] > stamp or (
                row["lease_until"] is not None and row["lease_until"] > stamp
            ):
                db.rollback()
                return None
            db.execute("""
                UPDATE provider_poll_state
                SET lease_until=?, lease_token=?, last_attempt_at=?, updated_at=?
                WHERE provider_id=?
            """, (lease_until, lease_token, stamp, stamp, provider_id))
            db.commit()
            return lease_token

    def renew(self, provider_id: str, *, lease_token: str, now: datetime) -> datetime:
        """Extend only the caller's still-live lease; stale workers cannot revive it."""
        if not isinstance(lease_token, str) or not lease_token:
            raise ValueError("lease_token must be non-empty")
        current = _utc(now)
        stamp = current.isoformat()
        lease_until = (current + timedelta(seconds=self.lease_seconds)).isoformat()
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT lease_until, lease_token FROM provider_poll_state WHERE provider_id=?",
                (provider_id,),
            ).fetchone()
            if row is None:
                db.rollback()
                raise KeyError(provider_id)
            if (row["lease_until"] is None or row["lease_until"] <= stamp
                    or not secrets.compare_digest(row["lease_token"] or "", lease_token)):
                db.rollback()
                raise RuntimeError("provider poll lease is missing or expired")
            db.execute(
                "UPDATE provider_poll_state SET lease_until=?, updated_at=? WHERE provider_id=?",
                (lease_until, stamp, provider_id),
            )
            db.commit()
        return current + timedelta(seconds=self.lease_seconds)

    def finish(self, provider_id: str, *, lease_token: str, success: bool,
               now: datetime, error_code: str | None = None) -> None:
        if not isinstance(lease_token, str) or not lease_token:
            raise ValueError("lease_token must be non-empty")
        if not isinstance(success, bool):
            raise ValueError("success must be boolean")
        current = _utc(now)
        stamp = current.isoformat()
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT interval_seconds, consecutive_failures, lease_until, lease_token FROM provider_poll_state WHERE provider_id=?",
                (provider_id,),
            ).fetchone()
            if row is None:
                db.rollback()
                raise KeyError(provider_id)
            if (row["lease_until"] is None or row["lease_until"] <= stamp
                    or not secrets.compare_digest(row["lease_token"] or "", lease_token)):
                db.rollback()
                raise RuntimeError("provider poll lease is missing or expired")
            failures = 0 if success else row["consecutive_failures"] + 1
            delay = row["interval_seconds"] if success else min(
                row["interval_seconds"] * (2 ** min(failures, 20)),
                self.maximum_backoff_seconds,
            )
            next_poll = (current + timedelta(seconds=delay)).isoformat()
            db.execute("""
                UPDATE provider_poll_state SET
                    next_poll_at=?, lease_until=NULL, lease_token=NULL, consecutive_failures=?,
                    last_success_at=CASE WHEN ? THEN ? ELSE last_success_at END,
                    last_error=?, updated_at=?
                WHERE provider_id=?
            """, (next_poll, failures, int(success), stamp,
                  None if success else (error_code or "provider_poll_failed")[:120],
                  stamp, provider_id))
            db.commit()

    def health(self, provider_id: str) -> dict | None:
        with closing(self._connect()) as db:
            row = db.execute(
                "SELECT * FROM provider_poll_state WHERE provider_id=?", (provider_id,)
            ).fetchone()
        return dict(row) if row else None
