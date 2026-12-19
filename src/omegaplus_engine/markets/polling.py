"""Durable, allowlist-gated provider polling leases and health state."""
from __future__ import annotations

from contextlib import closing
from datetime import datetime, timedelta, timezone
import secrets
import sqlite3
from pathlib import Path


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("polling timestamps must be timezone-aware")
    return value.astimezone(timezone.utc)


class ProviderPollingRegistry:
    """Single-host durable scheduler with leases, backoff, and quarantine."""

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
                CREATE TABLE IF NOT EXISTS provider_poll_maintenance (
                    singleton INTEGER PRIMARY KEY CHECK(singleton=1),
                    maintenance_token TEXT NOT NULL,
                    owner TEXT NOT NULL,
                    requested_at TEXT NOT NULL
                )
            """)
            db.execute("""
                CREATE TABLE IF NOT EXISTS provider_poll_worker_cycles (
                    worker_instance_id TEXT PRIMARY KEY,
                    worker_kind TEXT NOT NULL,
                    cycle_token TEXT NOT NULL,
                    started_at TEXT NOT NULL
                )
            """)
            db.execute("""
                CREATE TABLE IF NOT EXISTS provider_poll_maintenance_ack (
                    maintenance_token TEXT NOT NULL,
                    worker_instance_id TEXT NOT NULL,
                    worker_kind TEXT NOT NULL,
                    acknowledged_at TEXT NOT NULL,
                    PRIMARY KEY (maintenance_token, worker_instance_id, worker_kind)
                )
            """)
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
            db.execute("""
                CREATE TRIGGER IF NOT EXISTS provider_poll_events_no_update
                BEFORE UPDATE ON provider_poll_events
                BEGIN SELECT RAISE(ABORT, 'provider poll events are append-only'); END
            """)
            db.execute("""
                CREATE TRIGGER IF NOT EXISTS provider_poll_events_no_delete
                BEFORE DELETE ON provider_poll_events
                BEGIN SELECT RAISE(ABORT, 'provider poll events are append-only'); END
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
            maintenance = db.execute(
                "SELECT maintenance_token FROM provider_poll_maintenance WHERE singleton=1"
            ).fetchone()
            row = db.execute(
                """SELECT next_poll_at, lease_until, quarantined_at
                   FROM provider_poll_state WHERE provider_id=?""",
                (provider_id,),
            ).fetchone()
            if maintenance is not None or row is None or row["quarantined_at"] is not None or row["next_poll_at"] > stamp or (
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


    def acquire_maintenance(self, *, owner: str, now: datetime) -> str:
        """Block new provider claims; succeed only after every live lease has drained.

        The caller must retry while active leases remain. Since this check and the
        maintenance row are committed under BEGIN IMMEDIATE, a concurrent claim
        either wins first (and is observed as active) or is blocked afterwards.
        """
        if not isinstance(owner, str) or not owner.strip():
            raise ValueError("maintenance owner must be non-empty")
        stamp = _utc(now).isoformat()
        token = secrets.token_urlsafe(32)
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            current = db.execute(
                "SELECT maintenance_token FROM provider_poll_maintenance WHERE singleton=1"
            ).fetchone()
            if current is not None:
                db.rollback()
                raise RuntimeError("maintenance is already held")
            active = db.execute(
                "SELECT provider_id FROM provider_poll_state "
                "WHERE lease_until IS NOT NULL AND lease_until > ? LIMIT 1",
                (stamp,),
            ).fetchone()
            active_cycle = db.execute(
                "SELECT worker_instance_id FROM provider_poll_worker_cycles LIMIT 1"
            ).fetchone()
            if active is not None or active_cycle is not None:
                db.rollback()
                raise RuntimeError("provider workers still hold active leases or cycles")
            db.execute(
                "INSERT INTO provider_poll_maintenance "
                "(singleton,maintenance_token,owner,requested_at) VALUES (1,?,?,?)",
                (token, owner.strip()[:160], stamp),
            )
            db.commit()
        return token

    def release_maintenance(self, *, maintenance_token: str, now: datetime) -> None:
        """Release only the exact maintenance ownership token."""
        if not isinstance(maintenance_token, str) or not maintenance_token:
            raise ValueError("maintenance token must be non-empty")
        stamp = _utc(now).isoformat()
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT maintenance_token FROM provider_poll_maintenance WHERE singleton=1"
            ).fetchone()
            if row is None or not secrets.compare_digest(
                row["maintenance_token"], maintenance_token
            ):
                db.rollback()
                raise RuntimeError("maintenance ownership token is stale")
            db.execute("DELETE FROM provider_poll_maintenance WHERE singleton=1")
            db.commit()

    def maintenance_status(self) -> dict | None:
        """Return non-secret maintenance metadata, never the ownership token."""
        with closing(self._connect()) as db:
            row = db.execute(
                "SELECT owner,requested_at FROM provider_poll_maintenance WHERE singleton=1"
            ).fetchone()
        return dict(row) if row else None

    def request_maintenance(self, *, owner: str, now: datetime) -> str:
        """Block new provider claims immediately, even while existing workers drain."""
        if not isinstance(owner, str) or not owner.strip():
            raise ValueError("maintenance owner must be non-empty")
        stamp = _utc(now).isoformat()
        token = secrets.token_urlsafe(32)
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            current = db.execute(
                "SELECT maintenance_token FROM provider_poll_maintenance WHERE singleton=1"
            ).fetchone()
            if current is not None:
                db.rollback()
                raise RuntimeError("maintenance is already held")
            db.execute(
                "INSERT INTO provider_poll_maintenance "
                "(singleton,maintenance_token,owner,requested_at) VALUES (1,?,?,?)",
                (token, owner.strip()[:160], stamp),
            )
            db.commit()
        return token

    def begin_worker_cycle(
        self, *, worker_kind: str, worker_instance_id: str,
        cycle_token: str, now: datetime,
    ) -> bool:
        """Atomically refuse new work after maintenance is requested."""
        for value, field in (
            (worker_kind, "worker_kind"),
            (worker_instance_id, "worker_instance_id"),
            (cycle_token, "cycle_token"),
        ):
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{field} must be non-empty")
        stamp = _utc(now).isoformat()
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            maintenance = db.execute(
                "SELECT 1 FROM provider_poll_maintenance WHERE singleton=1"
            ).fetchone()
            if maintenance is not None:
                db.rollback()
                return False
            db.execute(
                """INSERT INTO provider_poll_worker_cycles
                   (worker_instance_id,worker_kind,cycle_token,started_at)
                   VALUES (?,?,?,?)""",
                (worker_instance_id, worker_kind[:100], cycle_token, stamp),
            )
            db.commit()
        return True

    def end_worker_cycle(
        self, *, worker_instance_id: str, cycle_token: str, now: datetime,
    ) -> None:
        """Close a cycle and acknowledge the currently held maintenance token."""
        stamp = _utc(now).isoformat()
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                """SELECT worker_kind,cycle_token FROM provider_poll_worker_cycles
                   WHERE worker_instance_id=?""",
                (worker_instance_id,),
            ).fetchone()
            if row is None or not secrets.compare_digest(row["cycle_token"], cycle_token):
                db.rollback()
                raise RuntimeError("worker cycle ownership is stale")
            maintenance = db.execute(
                "SELECT maintenance_token FROM provider_poll_maintenance WHERE singleton=1"
            ).fetchone()
            db.execute(
                "DELETE FROM provider_poll_worker_cycles WHERE worker_instance_id=?",
                (worker_instance_id,),
            )
            if maintenance is not None:
                db.execute(
                    """INSERT OR IGNORE INTO provider_poll_maintenance_ack
                       (maintenance_token,worker_instance_id,worker_kind,acknowledged_at)
                       VALUES (?,?,?,?)""",
                    (maintenance["maintenance_token"], worker_instance_id,
                     row["worker_kind"], stamp),
                )
            db.commit()

    def maintenance_readiness(self, *, maintenance_token: str, now: datetime) -> dict:
        """Report whether cooperating workers and provider leases have fully drained."""
        stamp = _utc(now).isoformat()
        with closing(self._connect()) as db:
            db.execute("BEGIN")
            row = db.execute(
                "SELECT maintenance_token FROM provider_poll_maintenance WHERE singleton=1"
            ).fetchone()
            if row is None or not secrets.compare_digest(
                row["maintenance_token"], maintenance_token
            ):
                db.rollback()
                raise RuntimeError("maintenance ownership token is stale")
            cycles = db.execute(
                """SELECT worker_instance_id,worker_kind,started_at
                   FROM provider_poll_worker_cycles ORDER BY worker_kind,worker_instance_id"""
            ).fetchall()
            leases = db.execute(
                """SELECT provider_id,lease_until FROM provider_poll_state
                   WHERE lease_until IS NOT NULL AND lease_until > ? ORDER BY provider_id""",
                (stamp,),
            ).fetchall()
            acknowledgements = db.execute(
                """SELECT worker_instance_id,worker_kind,acknowledged_at
                   FROM provider_poll_maintenance_ack WHERE maintenance_token=?
                   ORDER BY worker_kind,worker_instance_id""",
                (maintenance_token,),
            ).fetchall()
            db.commit()
        return {
            "ready": not cycles and not leases,
            "active_worker_cycles": [dict(item) for item in cycles],
            "active_provider_leases": [dict(item) for item in leases],
            "acknowledgements": [dict(item) for item in acknowledgements],
        }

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
        if not isinstance(actor, str) or not actor.strip():
            raise ValueError("actor must be a non-empty string")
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
            safe_error_code = None if success else (error_code or "provider_poll_failed")[:120]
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
            db.execute("""
                INSERT INTO provider_poll_events
                    (provider_id, event_type, reason_code, actor, occurred_at)
                VALUES (?, ?, ?, ?, ?)
            """, (provider_id, "poll_succeeded" if success else "poll_failed",
                  "ok" if success else safe_error_code, actor.strip()[:120], stamp))
            db.commit()

    def quarantine(self, provider_id: str, *, lease_token: str, reason_code: str,
                   actor: str, now: datetime) -> None:
        """Stop polling after an integrity, authorization, or schema failure."""
        if not lease_token or not actor.strip() or not reason_code.strip():
            raise ValueError("lease token, actor, and reason code are required")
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
            """, (stamp, reason_code[:120], reason_code[:120], stamp, provider_id))
            db.execute("""
                INSERT INTO provider_poll_events
                    (provider_id, event_type, reason_code, actor, occurred_at)
                VALUES (?, 'quarantined', ?, ?, ?)
            """, (provider_id, reason_code[:120], actor, stamp))
            db.commit()

    def clear_quarantine(self, provider_id: str, *, reviewed_by: str,
                         reason: str, now: datetime) -> None:
        """Explicitly re-enable a feed after an identified review; never automatic."""
        if not reviewed_by.strip() or not reason.strip():
            raise ValueError("reviewer and review reason are required")
        stamp = _utc(now).isoformat()
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT quarantined_at FROM provider_poll_state WHERE provider_id=?",
                (provider_id,),
            ).fetchone()
            if row is None:
                db.rollback()
                raise KeyError(provider_id)
            if row["quarantined_at"] is None:
                db.rollback()
                raise RuntimeError("provider is not quarantined")
            db.execute("""
                UPDATE provider_poll_state SET quarantined_at=NULL, quarantine_reason=NULL,
                    consecutive_failures=0, last_error=NULL, next_poll_at=?,
                    updated_at=? WHERE provider_id=?
            """, (stamp, stamp, provider_id))
            db.execute("""
                INSERT INTO provider_poll_events
                    (provider_id, event_type, reason_code, actor, occurred_at)
                VALUES (?, 'quarantine_cleared', ?, ?, ?)
            """, (provider_id, reason[:120], reviewed_by, stamp))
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
