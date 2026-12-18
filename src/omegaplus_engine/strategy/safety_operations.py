"""Durable, transactional safety-operation outbox.

Safety requests are persisted before a worker attempts them. Applying the
eligibility state and marking the operation committed share one SQLite
transaction, so a crash cannot leave a committed suspension with a pending
outbox row (or vice versa). This queue is control-plane infrastructure only.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
import secrets
import sqlite3

from .market_eligibility import MarketEligibilityState


def _utc(value: datetime, field: str) -> str:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _event_id(kind: str, payload: dict) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return kind + "_" + hashlib.sha256(encoded.encode("utf-8")).hexdigest()[:32]


class SafetyOperationOutbox:
    """Durable worker queue sharing the eligibility registry's SQLite store."""

    def __init__(
        self, registry, *, max_attempts: int = 5,
        initial_backoff_seconds: float = 2.0,
        max_backoff_seconds: float = 300.0,
    ) -> None:
        if isinstance(max_attempts, bool) or not isinstance(max_attempts, int) or max_attempts < 1:
            raise ValueError("max_attempts must be a positive integer")
        for name, value in (
            ("initial_backoff_seconds", initial_backoff_seconds),
            ("max_backoff_seconds", max_backoff_seconds),
        ):
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
                raise ValueError(f"{name} must be finite and non-negative")
        if max_backoff_seconds < initial_backoff_seconds:
            raise ValueError("max_backoff_seconds must be at least initial_backoff_seconds")
        self.registry = registry
        self.max_attempts = max_attempts
        self.initial_backoff_seconds = float(initial_backoff_seconds)
        self.max_backoff_seconds = float(max_backoff_seconds)
        with registry._lock:
            registry._db.executescript("""
                CREATE TABLE IF NOT EXISTS safety_operations (
                    operation_id TEXT PRIMARY KEY,
                    market_id TEXT NOT NULL,
                    target_state TEXT NOT NULL CHECK(target_state IN ('suspended', 'rejected')),
                    reason TEXT NOT NULL,
                    actor TEXT NOT NULL,
                    occurred_at_utc TEXT NOT NULL,
                    status TEXT NOT NULL CHECK(status IN (
                        'pending', 'leased', 'retry_wait', 'committed', 'dead_letter'
                    )),
                    attempts INTEGER NOT NULL DEFAULT 0 CHECK(attempts >= 0),
                    next_retry_at_utc TEXT,
                    lease_owner TEXT,
                    lease_token TEXT,
                    lease_expires_at_utc TEXT,
                    last_error TEXT,
                    eligibility_event_id TEXT,
                    created_at_utc TEXT NOT NULL,
                    updated_at_utc TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_safety_operations_ready
                    ON safety_operations(status, next_retry_at_utc, lease_expires_at_utc, created_at_utc);
                CREATE TABLE IF NOT EXISTS safety_operation_events (
                    sequence_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_id TEXT NOT NULL UNIQUE,
                    operation_id TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    actor TEXT NOT NULL,
                    occurred_at_utc TEXT NOT NULL,
                    detail_json TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_safety_operation_events_operation
                    ON safety_operation_events(operation_id, sequence_id);
                CREATE TABLE IF NOT EXISTS safety_worker_heartbeats (
                    sequence_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    heartbeat_id TEXT NOT NULL UNIQUE,
                    worker_id TEXT NOT NULL,
                    status TEXT NOT NULL CHECK(status IN ('active', 'idle', 'degraded', 'stopped')),
                    occurred_at_utc TEXT NOT NULL,
                    detail_json TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_safety_worker_heartbeats_latest
                    ON safety_worker_heartbeats(worker_id, sequence_id);
                CREATE TRIGGER IF NOT EXISTS safety_worker_heartbeats_no_update
                    BEFORE UPDATE ON safety_worker_heartbeats
                    BEGIN SELECT RAISE(ABORT, 'worker heartbeat history is append-only'); END;
                CREATE TRIGGER IF NOT EXISTS safety_worker_heartbeats_no_delete
                    BEFORE DELETE ON safety_worker_heartbeats
                    BEGIN SELECT RAISE(ABORT, 'worker heartbeat history is append-only'); END;
                CREATE TRIGGER IF NOT EXISTS safety_operation_events_no_update
                    BEFORE UPDATE ON safety_operation_events
                    BEGIN SELECT RAISE(ABORT, 'safety operation events are append-only'); END;
                CREATE TRIGGER IF NOT EXISTS safety_operation_events_no_delete
                    BEFORE DELETE ON safety_operation_events
                    BEGIN SELECT RAISE(ABORT, 'safety operation events are append-only'); END;
            """)

    def _append_audit(self, operation_id: str, event_type: str, actor: str,
                      occurred_at: str, detail: dict) -> None:
        payload = {
            "operation_id": operation_id, "event_type": event_type,
            "actor": actor, "occurred_at_utc": occurred_at, "detail": detail,
        }
        self.registry._db.execute(
            "INSERT OR IGNORE INTO safety_operation_events "
            "(event_id, operation_id, event_type, actor, occurred_at_utc, detail_json) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (_event_id("safety_op", payload), operation_id, event_type, actor,
             occurred_at, json.dumps(detail, sort_keys=True, separators=(",", ":"))),
        )

    def enqueue(
        self, market_id: str, target_state: MarketEligibilityState | str, *,
        reason: str, actor: str, occurred_at_utc: datetime,
    ) -> dict:
        if not isinstance(market_id, str) or not market_id.strip():
            raise ValueError("market_id must be non-empty")
        market = market_id.strip()
        try:
            state = MarketEligibilityState(target_state)
        except (TypeError, ValueError) as exc:
            raise ValueError("unknown safety target state") from exc
        if state not in {MarketEligibilityState.SUSPENDED, MarketEligibilityState.REJECTED}:
            raise ValueError("safety outbox accepts only suspended or rejected states")
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError("reason must be non-empty")
        if not isinstance(actor, str) or not actor.strip() or actor.strip().casefold() in {
            "system", "automated", "anonymous", "ci", "workflow",
        }:
            raise ValueError("safety requests require an accountable actor")
        occurred = _utc(occurred_at_utc, "occurred_at_utc")
        payload = {
            "market_id": market, "target_state": state.value,
            "reason": reason.strip(), "actor": actor.strip(),
            "occurred_at_utc": occurred,
        }
        operation_id = _event_id("safety_request", payload)
        now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        with self.registry._lock:
            db = self.registry._db
            db.execute("BEGIN IMMEDIATE")
            try:
                inserted = db.execute(
                    "INSERT OR IGNORE INTO safety_operations "
                    "(operation_id, market_id, target_state, reason, actor, occurred_at_utc, "
                    "status, attempts, created_at_utc, updated_at_utc) "
                    "VALUES (?, ?, ?, ?, ?, ?, 'pending', 0, ?, ?)",
                    (operation_id, market, state.value, reason.strip(), actor.strip(), occurred, now, now),
                )
                if inserted.rowcount == 1:
                    self._append_audit(operation_id, "requested", actor.strip(), now, payload)
                row = db.execute(
                    "SELECT * FROM safety_operations WHERE operation_id = ?", (operation_id,)
                ).fetchone()
                db.execute("COMMIT")
            except BaseException:
                db.execute("ROLLBACK")
                raise
        return dict(row)

    def claim(
        self, worker_id: str, *, now: datetime, lease_seconds: float = 30.0,
    ) -> dict | None:
        if not isinstance(worker_id, str) or not worker_id.strip():
            raise ValueError("worker_id must be non-empty")
        if isinstance(lease_seconds, bool) or not isinstance(lease_seconds, (int, float)) or not math.isfinite(lease_seconds) or lease_seconds <= 0:
            raise ValueError("lease_seconds must be finite and positive")
        timestamp = _utc(now, "now")
        expires = (now.astimezone(timezone.utc) + timedelta(seconds=lease_seconds)).isoformat().replace("+00:00", "Z")
        token = secrets.token_hex(24)
        with self.registry._lock:
            db = self.registry._db
            db.execute("BEGIN IMMEDIATE")
            try:
                exhausted = db.execute(
                    "SELECT operation_id, actor FROM safety_operations "
                    "WHERE attempts >= ? AND (status = 'pending' OR "
                    "(status = 'retry_wait' AND next_retry_at_utc <= ?) OR "
                    "(status = 'leased' AND lease_expires_at_utc <= ?))",
                    (self.max_attempts, timestamp, timestamp),
                ).fetchall()
                for item in exhausted:
                    db.execute(
                        "UPDATE safety_operations SET status='dead_letter', lease_owner=NULL, "
                        "lease_token=NULL, lease_expires_at_utc=NULL, last_error=COALESCE(last_error, "
                        "'maximum attempts exhausted'), updated_at_utc=? WHERE operation_id=?",
                        (timestamp, item["operation_id"]),
                    )
                    self._append_audit(item["operation_id"], "dead_lettered", worker_id.strip(),
                                       timestamp, {"reason": "maximum attempts exhausted"})
                row = db.execute(
                    "SELECT * FROM safety_operations WHERE attempts < ? AND "
                    "(status = 'pending' OR (status = 'retry_wait' AND next_retry_at_utc <= ?) "
                    "OR (status = 'leased' AND lease_expires_at_utc <= ?)) "
                    "ORDER BY created_at_utc, operation_id LIMIT 1",
                    (self.max_attempts, timestamp, timestamp),
                ).fetchone()
                if row is None:
                    db.execute("COMMIT")
                    return None
                attempt = int(row["attempts"]) + 1
                db.execute(
                    "UPDATE safety_operations SET status='leased', attempts=?, lease_owner=?, "
                    "lease_token=?, lease_expires_at_utc=?, next_retry_at_utc=NULL, updated_at_utc=? "
                    "WHERE operation_id=?",
                    (attempt, worker_id.strip(), token, expires, timestamp, row["operation_id"]),
                )
                self._append_audit(row["operation_id"], "claimed", worker_id.strip(), timestamp,
                                   {"attempt": attempt, "lease_expires_at_utc": expires})
                claimed = db.execute(
                    "SELECT * FROM safety_operations WHERE operation_id=?", (row["operation_id"],)
                ).fetchone()
                db.execute("COMMIT")
            except BaseException:
                db.execute("ROLLBACK")
                raise
        return dict(claimed)

    def complete(self, operation_id: str, lease_token: str, *, committed_at: datetime) -> dict:
        completed_at = _utc(committed_at, "committed_at")
        with self.registry._lock:
            db = self.registry._db
            db.execute("BEGIN IMMEDIATE")
            try:
                row = db.execute(
                    "SELECT * FROM safety_operations WHERE operation_id=?", (operation_id,)
                ).fetchone()
                if row is None:
                    raise KeyError("unknown safety operation")
                if row["status"] == "committed":
                    event = db.execute(
                        "SELECT event_id, market_id, state, reason, evidence_fingerprint, actor, occurred_at_utc "
                        "FROM market_eligibility_events WHERE event_id=?",
                        (row["eligibility_event_id"],),
                    ).fetchone()
                    db.execute("COMMIT")
                    return dict(event) if event else {"operation_id": operation_id, "status": "committed"}
                if row["status"] != "leased" or not lease_token or row["lease_token"] != lease_token:
                    raise PermissionError("safety operation lease is not owned by this worker")
                if row["lease_expires_at_utc"] <= completed_at:
                    raise PermissionError("safety operation lease has expired")
                payload = {
                    "market_id": row["market_id"], "state": row["target_state"],
                    "reason": row["reason"], "evidence_fingerprint": None,
                    "actor": row["actor"], "occurred_at_utc": completed_at,
                }
                eligibility_event_id = _event_id("market_eligibility", payload)
                db.execute(
                    "INSERT OR IGNORE INTO market_eligibility_events "
                    "(event_id, market_id, state, reason, evidence_fingerprint, actor, occurred_at_utc) "
                    "VALUES (?, ?, ?, ?, NULL, ?, ?)",
                    (eligibility_event_id, row["market_id"], row["target_state"],
                     row["reason"], row["actor"], completed_at),
                )
                db.execute(
                    "UPDATE safety_operations SET status='committed', lease_owner=NULL, lease_token=NULL, "
                    "lease_expires_at_utc=NULL, next_retry_at_utc=NULL, last_error=NULL, "
                    "eligibility_event_id=?, updated_at_utc=? WHERE operation_id=?",
                    (eligibility_event_id, completed_at, operation_id),
                )
                self._append_audit(operation_id, "committed", row["actor"], completed_at,
                                   {"eligibility_event_id": eligibility_event_id})
                event = db.execute(
                    "SELECT event_id, market_id, state, reason, evidence_fingerprint, actor, occurred_at_utc "
                    "FROM market_eligibility_events WHERE event_id=?", (eligibility_event_id,)
                ).fetchone()
                db.execute("COMMIT")
            except BaseException:
                db.execute("ROLLBACK")
                raise
        return dict(event)

    def fail(
        self, operation_id: str, lease_token: str, *, error: str,
        retryable: bool, now: datetime,
    ) -> dict:
        if not isinstance(error, str) or not error.strip():
            raise ValueError("error must be non-empty")
        if not isinstance(retryable, bool):
            raise ValueError("retryable must be boolean")
        timestamp = _utc(now, "now")
        with self.registry._lock:
            db = self.registry._db
            db.execute("BEGIN IMMEDIATE")
            try:
                row = db.execute("SELECT * FROM safety_operations WHERE operation_id=?",
                                 (operation_id,)).fetchone()
                if row is None:
                    raise KeyError("unknown safety operation")
                if row["status"] != "leased" or not lease_token or row["lease_token"] != lease_token:
                    raise PermissionError("safety operation lease is not owned by this worker")
                if row["lease_expires_at_utc"] <= timestamp:
                    raise PermissionError("safety operation lease has expired")
                can_retry = retryable and int(row["attempts"]) < self.max_attempts
                status = "retry_wait" if can_retry else "dead_letter"
                delay = min(self.max_backoff_seconds,
                            self.initial_backoff_seconds * (2 ** max(0, int(row["attempts"]) - 1)))
                next_retry = (now.astimezone(timezone.utc) + timedelta(seconds=delay)).isoformat().replace("+00:00", "Z") if can_retry else None
                db.execute(
                    "UPDATE safety_operations SET status=?, next_retry_at_utc=?, lease_owner=NULL, "
                    "lease_token=NULL, lease_expires_at_utc=NULL, last_error=?, updated_at_utc=? "
                    "WHERE operation_id=?",
                    (status, next_retry, error.strip()[:2000], timestamp, operation_id),
                )
                self._append_audit(operation_id, "retry_scheduled" if can_retry else "dead_lettered",
                                   row["lease_owner"], timestamp,
                                   {"error": error.strip()[:2000], "retryable": retryable,
                                    "next_retry_at_utc": next_retry})
                result = db.execute("SELECT * FROM safety_operations WHERE operation_id=?",
                                    (operation_id,)).fetchone()
                db.execute("COMMIT")
            except BaseException:
                db.execute("ROLLBACK")
                raise
        return dict(result)

    def record_worker_heartbeat(
        self, worker_id: str, *, status: str, now: datetime, detail: dict | None = None,
    ) -> dict:
        """Append an operator-visible worker heartbeat; this does not run a supervisor."""
        if not isinstance(worker_id, str) or not worker_id.strip():
            raise ValueError("worker_id must be non-empty")
        if status not in {"active", "idle", "degraded", "stopped"}:
            raise ValueError("unknown worker heartbeat status")
        if detail is None:
            detail = {}
        if not isinstance(detail, dict):
            raise ValueError("heartbeat detail must be a dictionary")
        timestamp = _utc(now, "now")
        payload = {
            "worker_id": worker_id.strip(), "status": status,
            "occurred_at_utc": timestamp, "detail": detail,
        }
        heartbeat_id = _event_id("worker_heartbeat", payload)
        with self.registry._lock:
            db = self.registry._db
            db.execute(
                "INSERT OR IGNORE INTO safety_worker_heartbeats "
                "(heartbeat_id, worker_id, status, occurred_at_utc, detail_json) "
                "VALUES (?, ?, ?, ?, ?)",
                (heartbeat_id, worker_id.strip(), status, timestamp,
                 json.dumps(detail, sort_keys=True, separators=(",", ":"), allow_nan=False)),
            )
            row = db.execute(
                "SELECT * FROM safety_worker_heartbeats WHERE heartbeat_id=?",
                (heartbeat_id,),
            ).fetchone()
        return dict(row)

    def worker_health_summary(
        self, *, now: datetime, stale_after_seconds: float = 60.0,
    ) -> dict:
        """Report latest persisted heartbeat per worker; never infer process liveness."""
        timestamp = _utc(now, "now")
        if (isinstance(stale_after_seconds, bool)
                or not isinstance(stale_after_seconds, (int, float))
                or not math.isfinite(stale_after_seconds) or stale_after_seconds <= 0):
            raise ValueError("stale_after_seconds must be finite and positive")
        with self.registry._lock:
            rows = self.registry._db.execute(
                "SELECT h.* FROM safety_worker_heartbeats h "
                "JOIN (SELECT worker_id, MAX(sequence_id) AS latest_sequence "
                "FROM safety_worker_heartbeats GROUP BY worker_id) latest "
                "ON h.worker_id=latest.worker_id AND h.sequence_id=latest.latest_sequence "
                "ORDER BY h.worker_id"
            ).fetchall()
        observed = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
        workers = []
        for row in rows:
            heartbeat_at = datetime.fromisoformat(row["occurred_at_utc"].replace("Z", "+00:00"))
            age = max(0.0, (observed - heartbeat_at).total_seconds())
            workers.append({
                "worker_id": row["worker_id"], "status": row["status"],
                "last_heartbeat_at_utc": row["occurred_at_utc"],
                "age_seconds": age, "stale": age > stale_after_seconds,
                "detail": json.loads(row["detail_json"]),
            })
        return {
            "monitoring_configured": bool(workers),
            "workers": workers,
            "stale_workers": sum(worker["stale"] for worker in workers),
            "observed_at_utc": timestamp,
            "stale_after_seconds": float(stale_after_seconds),
        }

    def status_summary(self, *, now: datetime) -> dict:
        """Return queue health counts without mutating or claiming operations."""
        timestamp = _utc(now, "now")
        with self.registry._lock:
            rows = self.registry._db.execute(
                "SELECT status, COUNT(*) AS count FROM safety_operations GROUP BY status"
            ).fetchall()
            expired = self.registry._db.execute(
                "SELECT COUNT(*) AS count FROM safety_operations "
                "WHERE status='leased' AND lease_expires_at_utc <= ?", (timestamp,)
            ).fetchone()["count"]
            oldest = self.registry._db.execute(
                "SELECT MIN(created_at_utc) AS created FROM safety_operations "
                "WHERE status IN ('pending', 'retry_wait', 'leased', 'dead_letter')"
            ).fetchone()["created"]
        counts = {name: 0 for name in
                  ("pending", "leased", "retry_wait", "committed", "dead_letter")}
        counts.update({row["status"]: int(row["count"]) for row in rows})
        oldest_age = None
        if oldest is not None:
            oldest_age = max(
                0.0,
                (datetime.fromisoformat(timestamp.replace("Z", "+00:00")) -
                 datetime.fromisoformat(oldest.replace("Z", "+00:00"))).total_seconds(),
            )
        return {
            "counts": counts,
            "expired_leases": int(expired),
            "oldest_unresolved_age_seconds": oldest_age,
            "observed_at_utc": timestamp,
        }

    def requeue_dead_letter(
        self, operation_id: str, *, actor: str, reason: str,
        evidence_reference: str, occurred_at_utc: datetime,
    ) -> dict:
        """Explicitly reopen a dead letter with accountable operator evidence."""
        if not isinstance(actor, str) or not actor.strip() or actor.strip().casefold() in {
            "system", "automated", "anonymous", "ci", "workflow",
        }:
            raise ValueError("dead-letter recovery requires an accountable actor")
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError("requeue reason must be non-empty")
        if not isinstance(evidence_reference, str) or not evidence_reference.strip():
            raise ValueError("evidence_reference must be non-empty")
        timestamp = _utc(occurred_at_utc, "occurred_at_utc")
        with self.registry._lock:
            db = self.registry._db
            db.execute("BEGIN IMMEDIATE")
            try:
                row = db.execute(
                    "SELECT * FROM safety_operations WHERE operation_id=?", (operation_id,)
                ).fetchone()
                if row is None:
                    raise KeyError("unknown safety operation")
                if row["status"] != "dead_letter":
                    raise ValueError("only dead-letter operations can be requeued")
                db.execute(
                    "UPDATE safety_operations SET status='pending', attempts=0, "
                    "next_retry_at_utc=NULL, lease_owner=NULL, lease_token=NULL, "
                    "lease_expires_at_utc=NULL, last_error=NULL, updated_at_utc=? "
                    "WHERE operation_id=?",
                    (timestamp, operation_id),
                )
                self._append_audit(
                    operation_id, "operator_requeued", actor.strip(), timestamp,
                    {"reason": reason.strip(),
                     "evidence_reference": evidence_reference.strip()},
                )
                result = db.execute(
                    "SELECT * FROM safety_operations WHERE operation_id=?", (operation_id,)
                ).fetchone()
                db.execute("COMMIT")
            except BaseException:
                db.execute("ROLLBACK")
                raise
        return dict(result)

    def get(self, operation_id: str) -> dict:
        with self.registry._lock:
            row = self.registry._db.execute(
                "SELECT * FROM safety_operations WHERE operation_id=?", (operation_id,)
            ).fetchone()
            events = self.registry._db.execute(
                "SELECT event_id, event_type, actor, occurred_at_utc, detail_json "
                "FROM safety_operation_events WHERE operation_id=? ORDER BY sequence_id",
                (operation_id,),
            ).fetchall()
        if row is None:
            raise KeyError("unknown safety operation")
        result = dict(row)
        result["events"] = [
            {**dict(event), "detail": json.loads(event["detail_json"])} for event in events
        ]
        return result
