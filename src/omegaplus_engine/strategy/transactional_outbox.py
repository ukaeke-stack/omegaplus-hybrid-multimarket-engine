"""Durable, account-scoped transactional outbox with leased delivery and dead letters.

The outbox provides persistence and delivery bookkeeping only. Callers remain
responsible for invoking downstream handlers and making those handlers
idempotent using the event_id supplied here.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import json
import sqlite3
from typing import Any
from uuid import uuid4


@dataclass(frozen=True)
class OutboxEvent:
    account_id: str
    event_id: str
    event_type: str
    payload: dict[str, Any]
    attempts: int
    lease_token: str
    lease_expires_at_utc: str


class TransactionalOutbox:
    """SQLite-backed outbox with atomic claims, bounded retries and dead letters."""

    def __init__(
        self,
        database: str = ":memory:",
        *,
        default_max_attempts: int = 5,
        base_retry_seconds: int = 5,
        max_retry_seconds: int = 3600,
        busy_timeout_ms: int = 5000,
    ) -> None:
        for name, value in (
            ("default_max_attempts", default_max_attempts),
            ("base_retry_seconds", base_retry_seconds),
            ("max_retry_seconds", max_retry_seconds),
            ("busy_timeout_ms", busy_timeout_ms),
        ):
            if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                raise ValueError(f"{name} must be a positive integer")
        if max_retry_seconds < base_retry_seconds:
            raise ValueError("max_retry_seconds must be >= base_retry_seconds")
        self.default_max_attempts = default_max_attempts
        self.base_retry_seconds = base_retry_seconds
        self.max_retry_seconds = max_retry_seconds
        self._db = sqlite3.connect(database, timeout=busy_timeout_ms / 1000)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys = ON")
        self._db.execute(f"PRAGMA busy_timeout = {busy_timeout_ms}")
        if database != ":memory:":
            self._db.execute("PRAGMA journal_mode = WAL")
            self._db.execute("PRAGMA synchronous = FULL")
        self._db.executescript("""
        CREATE TABLE IF NOT EXISTS outbox_events (
            account_id TEXT NOT NULL,
            event_id TEXT NOT NULL,
            event_type TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            payload_sha256 TEXT NOT NULL,
            created_at_utc TEXT NOT NULL,
            available_at_utc TEXT NOT NULL,
            attempts INTEGER NOT NULL DEFAULT 0 CHECK(attempts >= 0),
            max_attempts INTEGER NOT NULL CHECK(max_attempts > 0),
            status TEXT NOT NULL CHECK(status IN ('pending','inflight','delivered','dead')),
            lease_token TEXT,
            lease_expires_at_utc TEXT,
            last_error TEXT,
            delivered_at_utc TEXT,
            PRIMARY KEY (account_id, event_id),
            CHECK (
                (status = 'inflight' AND lease_token IS NOT NULL AND lease_expires_at_utc IS NOT NULL)
                OR
                (status != 'inflight' AND lease_token IS NULL AND lease_expires_at_utc IS NULL)
            )
        );
        CREATE INDEX IF NOT EXISTS outbox_ready_idx
            ON outbox_events(status, available_at_utc, created_at_utc);
        CREATE TABLE IF NOT EXISTS outbox_dead_letters (
            account_id TEXT NOT NULL,
            event_id TEXT NOT NULL,
            dead_lettered_at_utc TEXT NOT NULL,
            final_error TEXT NOT NULL,
            attempts INTEGER NOT NULL,
            PRIMARY KEY (account_id, event_id),
            FOREIGN KEY (account_id, event_id)
                REFERENCES outbox_events(account_id, event_id)
        );
        CREATE TABLE IF NOT EXISTS outbox_delivery_audit (
            audit_id INTEGER PRIMARY KEY AUTOINCREMENT,
            account_id TEXT NOT NULL,
            event_id TEXT NOT NULL,
            action TEXT NOT NULL,
            occurred_at_utc TEXT NOT NULL,
            attempt INTEGER NOT NULL,
            detail TEXT
        );
        CREATE TRIGGER IF NOT EXISTS outbox_event_identity_immutable
        BEFORE UPDATE OF account_id,event_id,event_type,payload_json,payload_sha256,
                         created_at_utc,max_attempts ON outbox_events BEGIN
            SELECT RAISE(ABORT, 'outbox event identity is immutable');
        END;
        CREATE TRIGGER IF NOT EXISTS outbox_audit_no_update
        BEFORE UPDATE ON outbox_delivery_audit BEGIN
            SELECT RAISE(ABORT, 'outbox delivery audit is append-only');
        END;
        CREATE TRIGGER IF NOT EXISTS outbox_audit_no_delete
        BEFORE DELETE ON outbox_delivery_audit BEGIN
            SELECT RAISE(ABORT, 'outbox delivery audit is append-only');
        END;
        CREATE TRIGGER IF NOT EXISTS outbox_dead_letters_no_update
        BEFORE UPDATE ON outbox_dead_letters BEGIN
            SELECT RAISE(ABORT, 'dead-letter records are append-only');
        END;
        CREATE TRIGGER IF NOT EXISTS outbox_dead_letters_no_delete
        BEFORE DELETE ON outbox_dead_letters BEGIN
            SELECT RAISE(ABORT, 'dead-letter records are append-only');
        END;
        """)
        self._db.commit()

    @staticmethod
    def _required(value: str, field: str) -> str:
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{field} must be non-empty")
        return value.strip()

    @staticmethod
    def _timestamp(value: str, field: str) -> str:
        value = TransactionalOutbox._required(value, field)
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError(f"{field} must be an ISO-8601 timestamp") from exc
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise ValueError(f"{field} must be timezone-aware")
        return parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")

    @staticmethod
    def _now(now: datetime | None) -> datetime:
        value = now or datetime.now(timezone.utc)
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("now must be timezone-aware")
        return value.astimezone(timezone.utc)

    def enqueue(
        self,
        *,
        account_id: str,
        event_id: str,
        event_type: str,
        payload: dict[str, Any],
        created_at_utc: str,
        available_at_utc: str | None = None,
        max_attempts: int | None = None,
    ) -> dict[str, str]:
        account_id = self._required(account_id, "account_id")
        event_id = self._required(event_id, "event_id")
        event_type = self._required(event_type, "event_type")
        created = self._timestamp(created_at_utc, "created_at_utc")
        available = self._timestamp(available_at_utc or created, "available_at_utc")
        attempts_limit = max_attempts if max_attempts is not None else self.default_max_attempts
        if isinstance(attempts_limit, bool) or not isinstance(attempts_limit, int) or attempts_limit < 1:
            raise ValueError("max_attempts must be a positive integer")
        if not isinstance(payload, dict):
            raise ValueError("payload must be a dictionary")
        payload_json = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
        import hashlib
        digest = hashlib.sha256(payload_json.encode()).hexdigest()
        self._db.execute("BEGIN IMMEDIATE")
        try:
            existing = self._db.execute(
                "SELECT event_type,payload_sha256,created_at_utc,available_at_utc,max_attempts "
                "FROM outbox_events WHERE account_id=? AND event_id=?",
                (account_id, event_id),
            ).fetchone()
            if existing:
                expected = (event_type, digest, created, available, attempts_limit)
                actual = tuple(existing[key] for key in (
                    "event_type", "payload_sha256", "created_at_utc", "available_at_utc", "max_attempts"
                ))
                if actual != expected:
                    raise ValueError("conflicting reuse of outbox event identifier")
                self._db.commit()
                return {"status": "existing_event_reused", "event_id": event_id}
            self._db.execute(
                """INSERT INTO outbox_events
                (account_id,event_id,event_type,payload_json,payload_sha256,created_at_utc,
                 available_at_utc,attempts,max_attempts,status)
                VALUES (?,?,?,?,?,?,?,0,?,'pending')""",
                (account_id, event_id, event_type, payload_json, digest, created,
                 available, attempts_limit),
            )
            self._db.execute(
                "INSERT INTO outbox_delivery_audit(account_id,event_id,action,occurred_at_utc,attempt) "
                "VALUES(?,?,?,?,0)",
                (account_id, event_id, "enqueued", created),
            )
            self._db.commit()
        except Exception:
            self._db.rollback()
            raise
        return {"status": "event_enqueued", "event_id": event_id}

    def _dead_letter_expired(self, now_text: str) -> None:
        expired = self._db.execute(
            """SELECT account_id,event_id,attempts,last_error FROM outbox_events
            WHERE status='inflight' AND lease_expires_at_utc <= ? AND attempts >= max_attempts""",
            (now_text,),
        ).fetchall()
        for row in expired:
            self._db.execute(
                """UPDATE outbox_events SET status='dead',lease_token=NULL,
                lease_expires_at_utc=NULL,last_error=COALESCE(last_error,'delivery lease expired')
                WHERE account_id=? AND event_id=?""",
                (row["account_id"], row["event_id"]),
            )
            error = row["last_error"] or "delivery lease expired"
            self._db.execute(
                "INSERT OR IGNORE INTO outbox_dead_letters VALUES(?,?,?,?,?)",
                (row["account_id"], row["event_id"], now_text, error, row["attempts"]),
            )
            self._db.execute(
                "INSERT INTO outbox_delivery_audit(account_id,event_id,action,occurred_at_utc,attempt,detail) "
                "VALUES(?,?,?,?,?,?)",
                (row["account_id"], row["event_id"], "dead_lettered", now_text, row["attempts"], error),
            )

    def claim(
        self,
        *,
        worker_id: str,
        now: datetime,
        lease_seconds: int = 60,
        limit: int = 10,
        account_id: str | None = None,
    ) -> list[OutboxEvent]:
        worker_id = self._required(worker_id, "worker_id")
        instant = self._now(now)
        if isinstance(lease_seconds, bool) or not isinstance(lease_seconds, int) or lease_seconds <= 0:
            raise ValueError("lease_seconds must be a positive integer")
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 500:
            raise ValueError("limit must be an integer between 1 and 500")
        if account_id is not None:
            account_id = self._required(account_id, "account_id")
        now_text = instant.isoformat().replace("+00:00", "Z")
        lease_expiry = (instant + timedelta(seconds=lease_seconds)).isoformat().replace("+00:00", "Z")
        claimed: list[OutboxEvent] = []
        self._db.execute("BEGIN IMMEDIATE")
        try:
            # Expired leases are retried; exhausted events become durable dead letters.
            expired = self._db.execute(
                """SELECT account_id,event_id,attempts,max_attempts,last_error
                FROM outbox_events WHERE status='inflight' AND lease_expires_at_utc <= ?""",
                (now_text,),
            ).fetchall()
            for row in expired:
                if row["attempts"] >= row["max_attempts"]:
                    error = row["last_error"] or "delivery lease expired after final attempt"
                    self._db.execute(
                        """UPDATE outbox_events SET status='dead',lease_token=NULL,
                        lease_expires_at_utc=NULL,last_error=? WHERE account_id=? AND event_id=?""",
                        (error, row["account_id"], row["event_id"]),
                    )
                    self._db.execute(
                        "INSERT OR IGNORE INTO outbox_dead_letters VALUES(?,?,?,?,?)",
                        (row["account_id"], row["event_id"], now_text, error, row["attempts"]),
                    )
                    action = "dead_lettered"
                else:
                    self._db.execute(
                        """UPDATE outbox_events SET status='pending',lease_token=NULL,
                        lease_expires_at_utc=NULL,available_at_utc=? WHERE account_id=? AND event_id=?""",
                        (now_text, row["account_id"], row["event_id"]),
                    )
                    action = "lease_expired_requeued"
                self._db.execute(
                    "INSERT INTO outbox_delivery_audit(account_id,event_id,action,occurred_at_utc,attempt) "
                    "VALUES(?,?,?,?,?)",
                    (row["account_id"], row["event_id"], action, now_text, row["attempts"]),
                )
            self._dead_letter_expired(now_text)
            sql = """SELECT account_id,event_id,event_type,payload_json,attempts
                FROM outbox_events WHERE status='pending' AND available_at_utc <= ?
                AND attempts < max_attempts"""
            args: list[Any] = [now_text]
            if account_id is not None:
                sql += " AND account_id=?"
                args.append(account_id)
            sql += " ORDER BY available_at_utc,created_at_utc,event_id LIMIT ?"
            args.append(limit)
            rows = self._db.execute(sql, args).fetchall()
            for row in rows:
                token = f"{worker_id}:{uuid4().hex}"
                attempt = row["attempts"] + 1
                self._db.execute(
                    """UPDATE outbox_events SET status='inflight',attempts=?,
                    lease_token=?,lease_expires_at_utc=? WHERE account_id=? AND event_id=? AND status='pending'""",
                    (attempt, token, lease_expiry, row["account_id"], row["event_id"]),
                )
                self._db.execute(
                    "INSERT INTO outbox_delivery_audit(account_id,event_id,action,occurred_at_utc,attempt,detail) "
                    "VALUES(?,?,?,?,?,?)",
                    (row["account_id"], row["event_id"], "claimed", now_text, attempt, worker_id),
                )
                claimed.append(OutboxEvent(
                    account_id=row["account_id"], event_id=row["event_id"],
                    event_type=row["event_type"], payload=json.loads(row["payload_json"]),
                    attempts=attempt, lease_token=token, lease_expires_at_utc=lease_expiry,
                ))
            self._db.commit()
        except Exception:
            self._db.rollback()
            raise
        return claimed

    def extend_lease(
        self,
        *,
        account_id: str,
        event_id: str,
        lease_token: str,
        renewed_at_utc: str,
        lease_seconds: int,
    ) -> dict[str, str]:
        """Extend a live worker lease before expiry; stale workers cannot revive it."""
        account_id = self._required(account_id, "account_id")
        event_id = self._required(event_id, "event_id")
        lease_token = self._required(lease_token, "lease_token")
        renewed_at = self._timestamp(renewed_at_utc, "renewed_at_utc")
        if isinstance(lease_seconds, bool) or not isinstance(lease_seconds, int) or lease_seconds <= 0:
            raise ValueError("lease_seconds must be a positive integer")
        renewal_instant = datetime.fromisoformat(renewed_at.replace("Z", "+00:00"))
        new_expiry = (
            renewal_instant + timedelta(seconds=lease_seconds)
        ).isoformat().replace("+00:00", "Z")
        self._db.execute("BEGIN IMMEDIATE")
        try:
            row = self._db.execute(
                "SELECT attempts,status,lease_token,lease_expires_at_utc FROM outbox_events "
                "WHERE account_id=? AND event_id=?",
                (account_id, event_id),
            ).fetchone()
            if not row or row["status"] != "inflight" or row["lease_token"] != lease_token:
                raise PermissionError("lease renewal has no current matching lease")
            if renewed_at > row["lease_expires_at_utc"]:
                raise PermissionError("expired lease cannot be renewed")
            if new_expiry <= row["lease_expires_at_utc"]:
                raise ValueError("renewed lease must extend the existing expiry")
            self._db.execute(
                "UPDATE outbox_events SET lease_expires_at_utc=? "
                "WHERE account_id=? AND event_id=? AND lease_token=?",
                (new_expiry, account_id, event_id, lease_token),
            )
            self._db.execute(
                "INSERT INTO outbox_delivery_audit(account_id,event_id,action,occurred_at_utc,attempt,detail) "
                "VALUES(?,?,?,?,?,?)",
                (account_id, event_id, "lease_extended", renewed_at, row["attempts"], new_expiry),
            )
            self._db.commit()
        except Exception:
            self._db.rollback()
            raise
        return {"status": "lease_extended", "event_id": event_id, "lease_expires_at_utc": new_expiry}

    def acknowledge(self, *, account_id: str, event_id: str, lease_token: str, delivered_at_utc: str) -> None:
        account_id = self._required(account_id, "account_id")
        event_id = self._required(event_id, "event_id")
        lease_token = self._required(lease_token, "lease_token")
        delivered = self._timestamp(delivered_at_utc, "delivered_at_utc")
        self._db.execute("BEGIN IMMEDIATE")
        try:
            row = self._db.execute(
                "SELECT attempts,status,lease_token,lease_expires_at_utc FROM outbox_events WHERE account_id=? AND event_id=?",
                (account_id, event_id),
            ).fetchone()
            if not row or row["status"] != "inflight" or row["lease_token"] != lease_token:
                raise PermissionError("delivery acknowledgement has no current matching lease")
            if delivered > row["lease_expires_at_utc"]:
                raise PermissionError("delivery acknowledgement arrived after its lease expired")
            self._db.execute(
                """UPDATE outbox_events SET status='delivered',lease_token=NULL,
                lease_expires_at_utc=NULL,delivered_at_utc=? WHERE account_id=? AND event_id=?""",
                (delivered, account_id, event_id),
            )
            self._db.execute(
                "INSERT INTO outbox_delivery_audit(account_id,event_id,action,occurred_at_utc,attempt) "
                "VALUES(?,?,?,?,?)",
                (account_id, event_id, "delivered", delivered, row["attempts"]),
            )
            self._db.commit()
        except Exception:
            self._db.rollback()
            raise

    def fail(
        self,
        *,
        account_id: str,
        event_id: str,
        lease_token: str,
        error: str,
        failed_at_utc: str,
    ) -> dict[str, str]:
        account_id = self._required(account_id, "account_id")
        event_id = self._required(event_id, "event_id")
        lease_token = self._required(lease_token, "lease_token")
        error = self._required(error, "error")[:2000]
        failed_at = self._timestamp(failed_at_utc, "failed_at_utc")
        instant = datetime.fromisoformat(failed_at.replace("Z", "+00:00"))
        self._db.execute("BEGIN IMMEDIATE")
        try:
            row = self._db.execute(
                "SELECT attempts,max_attempts,status,lease_token,lease_expires_at_utc FROM outbox_events "
                "WHERE account_id=? AND event_id=?",
                (account_id, event_id),
            ).fetchone()
            if not row or row["status"] != "inflight" or row["lease_token"] != lease_token:
                raise PermissionError("delivery failure has no current matching lease")
            if failed_at > row["lease_expires_at_utc"]:
                raise PermissionError("delivery failure arrived after its lease expired")
            attempts = row["attempts"]
            if attempts >= row["max_attempts"]:
                self._db.execute(
                    """UPDATE outbox_events SET status='dead',lease_token=NULL,
                    lease_expires_at_utc=NULL,last_error=? WHERE account_id=? AND event_id=?""",
                    (error, account_id, event_id),
                )
                self._db.execute(
                    "INSERT INTO outbox_dead_letters VALUES(?,?,?,?,?)",
                    (account_id, event_id, failed_at, error, attempts),
                )
                status = "dead_lettered"
                detail = error
            else:
                delay = min(self.base_retry_seconds * (2 ** (attempts - 1)), self.max_retry_seconds)
                retry_at = (instant + timedelta(seconds=delay)).isoformat().replace("+00:00", "Z")
                self._db.execute(
                    """UPDATE outbox_events SET status='pending',lease_token=NULL,
                    lease_expires_at_utc=NULL,last_error=?,available_at_utc=?
                    WHERE account_id=? AND event_id=?""",
                    (error, retry_at, account_id, event_id),
                )
                status = "retry_scheduled"
                detail = error
            self._db.execute(
                "INSERT INTO outbox_delivery_audit(account_id,event_id,action,occurred_at_utc,attempt,detail) "
                "VALUES(?,?,?,?,?,?)",
                (account_id, event_id, status, failed_at, attempts, detail),
            )
            self._db.commit()
        except Exception:
            self._db.rollback()
            raise
        return {"status": status, "event_id": event_id}

    def redrive_dead_letter(
        self,
        *,
        account_id: str,
        event_id: str,
        new_event_id: str,
        redriven_at_utc: str,
        max_attempts: int | None = None,
    ) -> dict[str, str]:
        """Create a separately identified retry event while preserving the dead-letter record."""
        account_id = self._required(account_id, "account_id")
        event_id = self._required(event_id, "event_id")
        new_event_id = self._required(new_event_id, "new_event_id")
        if event_id == new_event_id:
            raise ValueError("redrive must use a new event identifier")
        redriven_at = self._timestamp(redriven_at_utc, "redriven_at_utc")
        attempts_limit = max_attempts if max_attempts is not None else self.default_max_attempts
        if isinstance(attempts_limit, bool) or not isinstance(attempts_limit, int) or attempts_limit < 1:
            raise ValueError("max_attempts must be a positive integer")
        self._db.execute("BEGIN IMMEDIATE")
        try:
            source = self._db.execute(
                """SELECT event_type,payload_json,payload_sha256,status
                FROM outbox_events WHERE account_id=? AND event_id=?""",
                (account_id, event_id),
            ).fetchone()
            dead_letter = self._db.execute(
                "SELECT 1 FROM outbox_dead_letters WHERE account_id=? AND event_id=?",
                (account_id, event_id),
            ).fetchone()
            if not source or source["status"] != "dead" or not dead_letter:
                raise ValueError("only a persisted dead-letter event can be redriven")
            if self._db.execute(
                "SELECT 1 FROM outbox_events WHERE account_id=? AND event_id=?",
                (account_id, new_event_id),
            ).fetchone():
                raise ValueError("redrive event identifier already exists")
            self._db.execute(
                """INSERT INTO outbox_events
                (account_id,event_id,event_type,payload_json,payload_sha256,created_at_utc,
                 available_at_utc,attempts,max_attempts,status)
                VALUES (?,?,?,?,?,?,?,0,?,'pending')""",
                (account_id, new_event_id, source["event_type"], source["payload_json"],
                 source["payload_sha256"], redriven_at, redriven_at, attempts_limit),
            )
            self._db.execute(
                "INSERT INTO outbox_delivery_audit(account_id,event_id,action,occurred_at_utc,attempt,detail) "
                "VALUES(?,?,?,?,0,?)",
                (account_id, event_id, "redriven_as_new_event", redriven_at, new_event_id),
            )
            self._db.execute(
                "INSERT INTO outbox_delivery_audit(account_id,event_id,action,occurred_at_utc,attempt,detail) "
                "VALUES(?,?,?,?,0,?)",
                (account_id, new_event_id, "created_from_dead_letter", redriven_at, event_id),
            )
            self._db.commit()
        except Exception:
            self._db.rollback()
            raise
        return {"status": "redrive_created", "source_event_id": event_id, "new_event_id": new_event_id}

    def get_event(self, *, account_id: str, event_id: str) -> dict[str, Any] | None:
        row = self._db.execute(
            "SELECT * FROM outbox_events WHERE account_id=? AND event_id=?",
            (self._required(account_id, "account_id"), self._required(event_id, "event_id")),
        ).fetchone()
        if row is None:
            return None
        item = dict(row)
        item["payload"] = json.loads(item.pop("payload_json"))
        return item

    def list_dead_letters(self, *, account_id: str) -> list[dict[str, Any]]:
        rows = self._db.execute(
            "SELECT * FROM outbox_dead_letters WHERE account_id=? ORDER BY dead_lettered_at_utc,event_id",
            (self._required(account_id, "account_id"),),
        ).fetchall()
        return [dict(row) for row in rows]

    def list_audit(self, *, account_id: str, event_id: str) -> list[dict[str, Any]]:
        rows = self._db.execute(
            "SELECT * FROM outbox_delivery_audit WHERE account_id=? AND event_id=? ORDER BY audit_id",
            (self._required(account_id, "account_id"), self._required(event_id, "event_id")),
        ).fetchall()
        return [dict(row) for row in rows]

    def close(self) -> None:
        self._db.close()


    def backup_to(self, destination: str) -> dict[str, Any]:
        """Create a consistent SQLite snapshot and verify its integrity before reporting success.

        The caller must place the destination on durable storage and manage retention,
        encryption, access controls, and off-host replication.
        """
        from pathlib import Path

        if not isinstance(destination, str) or not destination.strip():
            raise ValueError("destination must be a non-empty path")
        target = Path(destination).expanduser().resolve()
        if target == Path(":memory:"):
            raise ValueError("backup destination must be a filesystem path")
        source = self._db.execute("PRAGMA database_list").fetchone()
        source_path = Path(source["file"]).resolve() if source and source["file"] else None
        if source_path is not None and target == source_path:
            raise ValueError("backup destination must differ from the active database")
        target.parent.mkdir(parents=True, exist_ok=True)
        backup_db = sqlite3.connect(str(target))
        try:
            self._db.backup(backup_db)
            integrity = backup_db.execute("PRAGMA integrity_check").fetchone()[0]
            foreign_key_errors = backup_db.execute("PRAGMA foreign_key_check").fetchall()
            if integrity != "ok" or foreign_key_errors:
                raise sqlite3.DatabaseError(
                    f"backup verification failed: integrity={integrity!r}, "
                    f"foreign_key_errors={len(foreign_key_errors)}"
                )
            backup_db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            backup_db.commit()
        finally:
            backup_db.close()
        return {
            "status": "backup_verified",
            "destination": str(target),
            "integrity": integrity,
            "foreign_key_errors": len(foreign_key_errors),
        }

    @staticmethod
    def verify_database(database: str) -> dict[str, Any]:
        """Run SQLite integrity and foreign-key checks on an existing database."""
        from pathlib import Path

        if not isinstance(database, str) or not database.strip():
            raise ValueError("database must be a non-empty path")
        target = Path(database).expanduser().resolve()
        if not target.is_file():
            raise FileNotFoundError(str(target))
        connection = sqlite3.connect(f"{target.as_uri()}?mode=ro", uri=True)
        try:
            integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
            foreign_key_errors = connection.execute("PRAGMA foreign_key_check").fetchall()
        finally:
            connection.close()
        result = {
            "status": "verified" if integrity == "ok" and not foreign_key_errors else "failed",
            "database": str(target),
            "integrity": integrity,
            "foreign_key_errors": len(foreign_key_errors),
        }
        if result["status"] != "verified":
            raise sqlite3.DatabaseError(f"database verification failed: {result}")
        return result
