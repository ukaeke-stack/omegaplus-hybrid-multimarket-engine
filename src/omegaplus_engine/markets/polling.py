"""Durable, allowlist-gated provider polling leases and health state."""
from __future__ import annotations

from contextlib import closing
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
import hashlib
import json
import secrets
import sqlite3
from pathlib import Path


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("polling timestamps must be timezone-aware")
    return value.astimezone(timezone.utc)


def _audit_text(value: str, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty string")
    normalized = value.strip()
    if len(normalized) > 120:
        raise ValueError(f"{field} must be at most 120 characters")
    return normalized


class ProviderPollingRegistry:
    """Single-host durable scheduler with leases, backoff, and quarantine."""

    def __init__(self, database_path: str | Path, *, lease_seconds: int = 120,
                 maximum_backoff_seconds: int = 3600,
                 reviewer_authorizer: Callable[[str], bool] | None = None) -> None:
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
        self.reviewer_authorizer = reviewer_authorizer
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
                    updated_at TEXT NOT NULL,
                    quarantined_at TEXT,
                    quarantine_reason TEXT
                )
            """)
            columns = {row["name"] for row in db.execute(
                "PRAGMA table_info(provider_poll_state)"
            )}
            for name, declaration in (
                ("quarantined_at", "TEXT"),
                ("quarantine_reason", "TEXT"),
            ):
                if name not in columns:
                    db.execute(f"ALTER TABLE provider_poll_state ADD COLUMN {name} {declaration}")
            db.execute("""
                CREATE TABLE IF NOT EXISTS provider_poll_events (
                    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    provider_id TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    reason_code TEXT NOT NULL,
                    actor TEXT NOT NULL,
                    occurred_at TEXT NOT NULL
                )
            """)
            event_columns = {row["name"] for row in db.execute(
                "PRAGMA table_info(provider_poll_events)"
            )}
            for name in ("previous_hash", "event_hash"):
                if name not in event_columns:
                    db.execute(f"ALTER TABLE provider_poll_events ADD COLUMN {name} TEXT")
            # Rebuild missing hashes in event order for databases created before
            # hash chaining was introduced. Triggers are restored immediately.
            db.execute("DROP TRIGGER IF EXISTS provider_poll_events_no_update")
            db.execute("DROP TRIGGER IF EXISTS provider_poll_events_no_delete")
            previous_hash = ""
            for event in db.execute(
                "SELECT * FROM provider_poll_events ORDER BY event_id"
            ).fetchall():
                if event["event_hash"] and event["previous_hash"] is not None:
                    previous_hash = event["event_hash"]
                    continue
                digest = self._event_digest(
                    event["event_id"], event["provider_id"], event["event_type"],
                    event["reason_code"], event["actor"], event["occurred_at"],
                    previous_hash,
                )
                db.execute(
                    "UPDATE provider_poll_events SET previous_hash=?, event_hash=? WHERE event_id=?",
                    (previous_hash, digest, event["event_id"]),
                )
                previous_hash = digest
            db.execute("""
                CREATE TRIGGER provider_poll_events_no_update
                BEFORE UPDATE ON provider_poll_events
                BEGIN SELECT RAISE(ABORT, 'provider poll events are append-only'); END
            """)
            db.execute("""
                CREATE TRIGGER provider_poll_events_no_delete
                BEFORE DELETE ON provider_poll_events
                BEGIN SELECT RAISE(ABORT, 'provider poll events are append-only'); END
            """)

    @staticmethod
    def _event_digest(event_id: int, provider_id: str, event_type: str,
                      reason_code: str, actor: str, occurred_at: str,
                      previous_hash: str) -> str:
        canonical = json.dumps(
            [event_id, provider_id, event_type, reason_code, actor,
             occurred_at, previous_hash],
            ensure_ascii=False, separators=(",", ":"),
        ).encode("utf-8")
        return hashlib.sha256(canonical).hexdigest()

    @classmethod
    def _append_event(cls, db: sqlite3.Connection, provider_id: str,
                      event_type: str, reason_code: str, actor: str,
                      occurred_at: str) -> None:
        prior = db.execute(
            "SELECT event_id, event_hash FROM provider_poll_events ORDER BY event_id DESC LIMIT 1"
        ).fetchone()
        event_id = (prior["event_id"] + 1) if prior else 1
        previous_hash = (prior["event_hash"] or "") if prior else ""
        digest = cls._event_digest(
            event_id, provider_id, event_type, reason_code, actor,
            occurred_at, previous_hash,
        )
        db.execute("""
            INSERT INTO provider_poll_events
                (event_id, provider_id, event_type, reason_code, actor,
                 occurred_at, previous_hash, event_hash)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (event_id, provider_id, event_type, reason_code, actor,
              occurred_at, previous_hash, digest))

    def verify_event_chain(self) -> bool:
        """Verify event ordering and hash linkage; this is not an external trust anchor."""
        with closing(self._connect()) as db:
            rows = db.execute(
                "SELECT * FROM provider_poll_events ORDER BY event_id"
            ).fetchall()
        previous_hash = ""
        for event in rows:
            if event["previous_hash"] != previous_hash:
                return False
            expected = self._event_digest(
                event["event_id"], event["provider_id"], event["event_type"],
                event["reason_code"], event["actor"], event["occurred_at"],
                previous_hash,
            )
            if event["event_hash"] != expected:
                return False
            previous_hash = expected
        return True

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
                """SELECT next_poll_at, lease_until, quarantined_at
                   FROM provider_poll_state WHERE provider_id=?""",
                (provider_id,),
            ).fetchone()
            if row is None or row["quarantined_at"] is not None or row["next_poll_at"] > stamp or (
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


    def owns_active_lease(self, provider_id: str, *, lease_token: str,
                          now: datetime) -> bool:
        """Check whether this worker still owns a non-expired lease."""
        stamp = _utc(now).isoformat()
        with closing(self._connect()) as db:
            row = db.execute(
                "SELECT lease_until, lease_token FROM provider_poll_state WHERE provider_id=?",
                (provider_id,),
            ).fetchone()
        return bool(
            row is not None and row["lease_until"] is not None
            and row["lease_until"] > stamp
            and secrets.compare_digest(row["lease_token"] or "", lease_token)
        )

    def finish(self, provider_id: str, *, lease_token: str, success: bool,
               now: datetime, error_code: str | None = None,
               actor: str = "scheduler") -> None:
        if not isinstance(lease_token, str) or not lease_token:
            raise ValueError("lease_token must be non-empty")
        if not isinstance(success, bool):
            raise ValueError("success must be boolean")
        safe_actor = _audit_text(actor, "actor")
        safe_error_code = None if success else _audit_text(
            error_code or "provider_poll_failed", "error_code"
        )
        current = _utc(now)
        stamp = current.isoformat()
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                """SELECT interval_seconds, consecutive_failures, lease_until, lease_token
                   FROM provider_poll_state WHERE provider_id=?""",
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
                  safe_error_code, stamp, provider_id))
            # Keep every retryable outcome in the append-only audit stream;
            # health state alone only retains the latest failure.
            self._append_event(
                db, provider_id, "poll_succeeded" if success else "poll_failed",
                "ok" if success else safe_error_code, safe_actor, stamp,
            )
            db.commit()

    def quarantine(self, provider_id: str, *, lease_token: str, reason_code: str,
                   actor: str, now: datetime) -> None:
        """Stop polling after an integrity, authorization, or schema failure."""
        if not isinstance(lease_token, str) or not lease_token:
            raise ValueError("lease token is required")
        safe_actor = _audit_text(actor, "actor")
        safe_reason_code = _audit_text(reason_code, "reason_code")
        stamp = _utc(now).isoformat()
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
            db.execute("""
                UPDATE provider_poll_state SET
                    quarantined_at=?, quarantine_reason=?, last_error=?,
                    lease_until=NULL, lease_token=NULL, updated_at=?
                WHERE provider_id=?
            """, (stamp, safe_reason_code, safe_reason_code, stamp, provider_id))
            self._append_event(
                db, provider_id, "quarantined", safe_reason_code, safe_actor, stamp,
            )
            db.commit()

    def clear_quarantine(self, provider_id: str, *, reviewed_by: str,
                         reason: str, now: datetime) -> None:
        """Explicitly re-enable a feed after an identified review; never automatic."""
        if not isinstance(reviewed_by, str) or not reviewed_by.strip():
            raise ValueError("reviewer is required")
        if len(reviewed_by.strip()) > 120:
            raise ValueError("reviewer must be at most 120 characters")
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError("review reason is required")
        if len(reason.strip()) > 120:
            raise ValueError("review reason must be at most 120 characters")
        reviewer = reviewed_by.strip()
        review_reason = reason.strip()
        if self.reviewer_authorizer is None:
            raise PermissionError("quarantine recovery requires an authorized reviewer")
        try:
            authorized = self.reviewer_authorizer(reviewer)
        except Exception as exc:
            raise PermissionError("reviewer authorization could not be verified") from exc
        if authorized is not True:
            raise PermissionError("quarantine recovery requires an authorized reviewer")
        stamp = _utc(now).isoformat()
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                """SELECT quarantined_at, lease_until, lease_token
                   FROM provider_poll_state WHERE provider_id=?""",
                (provider_id,),
            ).fetchone()
            if row is None:
                db.rollback()
                raise KeyError(provider_id)
            if row["quarantined_at"] is None:
                db.rollback()
                raise RuntimeError("provider is not quarantined")
            # A quarantined feed must not retain a worker lease. Refuse recovery
            # if state is inconsistent rather than silently reviving a worker.
            if row["lease_until"] is not None or row["lease_token"] is not None:
                db.rollback()
                raise RuntimeError("quarantined provider still has an active lease")
            changed = db.execute("""
                UPDATE provider_poll_state SET quarantined_at=NULL, quarantine_reason=NULL,
                    consecutive_failures=0, last_error=NULL, next_poll_at=?,
                    updated_at=? WHERE provider_id=? AND quarantined_at IS NOT NULL
                    AND lease_until IS NULL AND lease_token IS NULL
            """, (stamp, stamp, provider_id)).rowcount
            if changed != 1:
                db.rollback()
                raise RuntimeError("provider quarantine state changed during recovery")
            self._append_event(
                db, provider_id, "quarantine_cleared", review_reason, reviewer, stamp,
            )
            db.commit()

    def events(self, provider_id: str) -> list[dict]:
        with closing(self._connect()) as db:
            rows = db.execute(
                "SELECT * FROM provider_poll_events WHERE provider_id=? ORDER BY event_id",
                (provider_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def health(self, provider_id: str) -> dict | None:
        with closing(self._connect()) as db:
            row = db.execute(
                "SELECT * FROM provider_poll_state WHERE provider_id=?", (provider_id,)
            ).fetchone()
        return dict(row) if row else None
