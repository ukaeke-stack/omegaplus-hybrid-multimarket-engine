"""Leased, bounded worker for durable provider-evidence retries.

The worker never creates a network client. A caller injects one dispatch
function; every attempt rechecks the provider registry immediately beforehand.
"""
from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable
from uuid import uuid4

from .provider_candidate_registry import ProviderCandidateRegistry


class EvidenceRetryWorker:
    """Claim due evidence retries once, with durable leases and safe audit logs."""

    def __init__(
        self, registry: ProviderCandidateRegistry, database_path: str | Path, *,
        dispatch: Callable[[dict], object], worker_id: str,
        clock: Callable[[], datetime], lease_seconds: int = 120,
        max_attempts: int = 5,
    ) -> None:
        if not isinstance(registry, ProviderCandidateRegistry):
            raise TypeError("a durable provider candidate registry is required")
        path = Path(database_path)
        if not path.is_absolute() or str(path) == ":memory:":
            raise ValueError("worker ledger must use an absolute durable database path")
        if not callable(dispatch) or not callable(clock):
            raise ValueError("dispatch and clock must be callable")
        if not worker_id.strip():
            raise ValueError("worker_id is required")
        if isinstance(lease_seconds, bool) or lease_seconds < 1:
            raise ValueError("lease_seconds must be a positive integer")
        if isinstance(max_attempts, bool) or max_attempts < 1:
            raise ValueError("max_attempts must be a positive integer")
        self.registry = registry
        self.path = str(path)
        self.dispatch = dispatch
        self.worker_id = worker_id
        self.clock = clock
        self.lease_seconds = lease_seconds
        self.max_attempts = max_attempts
        with closing(self._connect()) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS evidence_retry_leases (
                    retry_event_id INTEGER PRIMARY KEY,
                    provider_id TEXT NOT NULL,
                    evidence_kind TEXT NOT NULL,
                    lease_owner TEXT,
                    lease_until_utc TEXT,
                    attempt_count INTEGER NOT NULL DEFAULT 0,
                    terminal INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS evidence_retry_worker_events (
                    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    retry_event_id INTEGER NOT NULL,
                    provider_id TEXT NOT NULL,
                    evidence_kind TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    attempt_number INTEGER NOT NULL,
                    worker_id TEXT NOT NULL,
                    safe_code TEXT NOT NULL,
                    occurred_at_utc TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_evidence_retry_worker_events
                    ON evidence_retry_worker_events(retry_event_id,event_id);
                CREATE TRIGGER IF NOT EXISTS evidence_retry_worker_events_no_update
                BEFORE UPDATE ON evidence_retry_worker_events
                BEGIN SELECT RAISE(ABORT, 'worker event history is append-only'); END;
                CREATE TRIGGER IF NOT EXISTS evidence_retry_worker_events_no_delete
                BEFORE DELETE ON evidence_retry_worker_events
                BEGIN SELECT RAISE(ABORT, 'worker event history is append-only'); END;
            """)

    def _connect(self):
        db = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA busy_timeout=30000")
        return db

    @staticmethod
    def _utc(value: datetime) -> str:
        if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("worker clock must return timezone-aware datetimes")
        return value.astimezone(timezone.utc).isoformat()

    def _claim(self, retry: dict, now: datetime) -> tuple[str, int] | None:
        retry_id = int(retry["retry_event_id"])
        timestamp = self._utc(now)
        expires = self._utc(now + timedelta(seconds=self.lease_seconds))
        token = uuid4().hex
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT * FROM evidence_retry_leases WHERE retry_event_id=?", (retry_id,)
            ).fetchone()
            if row and row["terminal"]:
                db.commit()
                return None
            if row and row["lease_until_utc"] and row["lease_until_utc"] > timestamp:
                db.commit()
                return None
            previous_attempts = row["attempt_count"] if row else 0
            if previous_attempts >= self.max_attempts:
                if row:
                    db.execute(
                        "UPDATE evidence_retry_leases SET terminal=1,lease_owner=NULL,lease_until_utc=NULL WHERE retry_event_id=?",
                        (retry_id,),
                    )
                else:
                    db.execute(
                        """INSERT INTO evidence_retry_leases
                           (retry_event_id,provider_id,evidence_kind,attempt_count,terminal)
                           VALUES(?,?,?,?,1)""",
                        (retry_id,retry["provider_id"],retry["evidence_kind"],previous_attempts),
                    )
                db.execute(
                    """INSERT INTO evidence_retry_worker_events
                       (retry_event_id,provider_id,evidence_kind,event_type,attempt_number,
                        worker_id,safe_code,occurred_at_utc) VALUES(?,?,?,?,?,?,?,?)""",
                    (retry_id,retry["provider_id"],retry["evidence_kind"],"attempts_exhausted",
                     previous_attempts,self.worker_id,"max_attempts_reached",timestamp),
                )
                db.commit()
                return None
            attempt = previous_attempts + 1
            if row:
                event_type = "lease_reclaimed" if row["lease_until_utc"] else "lease_claimed"
                db.execute(
                    """UPDATE evidence_retry_leases SET lease_owner=?,lease_until_utc=?,
                       attempt_count=? WHERE retry_event_id=?""",
                    (token,expires,attempt,retry_id),
                )
            else:
                event_type = "lease_claimed"
                db.execute(
                    """INSERT INTO evidence_retry_leases
                       (retry_event_id,provider_id,evidence_kind,lease_owner,lease_until_utc,attempt_count)
                       VALUES(?,?,?,?,?,?)""",
                    (retry_id,retry["provider_id"],retry["evidence_kind"],token,expires,attempt),
                )
            db.execute(
                """INSERT INTO evidence_retry_worker_events
                   (retry_event_id,provider_id,evidence_kind,event_type,attempt_number,
                    worker_id,safe_code,occurred_at_utc) VALUES(?,?,?,?,?,?,?,?)""",
                (retry_id,retry["provider_id"],retry["evidence_kind"],event_type,
                 attempt,self.worker_id,"claimed",timestamp),
            )
            db.commit()
        return token, attempt

    def _finish(
        self, retry: dict, token: str, attempt: int, *, now: datetime,
        event_type: str, safe_code: str, terminal: bool,
    ) -> None:
        timestamp = self._utc(now)
        retry_id = int(retry["retry_event_id"])
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT lease_owner FROM evidence_retry_leases WHERE retry_event_id=?",
                (retry_id,),
            ).fetchone()
            if row is None or row["lease_owner"] != token:
                raise RuntimeError("worker lease was lost before completion")
            db.execute(
                """UPDATE evidence_retry_leases SET lease_owner=NULL,lease_until_utc=NULL,
                   terminal=? WHERE retry_event_id=?""",
                (1 if terminal else 0,retry_id),
            )
            db.execute(
                """INSERT INTO evidence_retry_worker_events
                   (retry_event_id,provider_id,evidence_kind,event_type,attempt_number,
                    worker_id,safe_code,occurred_at_utc) VALUES(?,?,?,?,?,?,?,?)""",
                (retry_id,retry["provider_id"],retry["evidence_kind"],event_type,
                 attempt,self.worker_id,safe_code,timestamp),
            )
            db.commit()

    def run_due_once(self) -> dict:
        """Process the currently due snapshot; duplicate workers cannot share a lease."""
        now = self.clock()
        self._utc(now)
        counts = {"claimed": 0, "completed": 0, "rescheduled": 0, "blocked": 0, "skipped": 0}
        for retry in self.registry.due_evidence_retries(now_utc=now):
            claim = self._claim(retry, now)
            if claim is None:
                counts["skipped"] += 1
                continue
            token, attempt = claim
            counts["claimed"] += 1
            provider_id = retry["provider_id"]
            kind = retry["evidence_kind"]
            # A different worker may have completed this retry after our due snapshot
            # was read. Recheck that this exact event is still the latest due event.
            still_due = {
                int(item["retry_event_id"])
                for item in self.registry.due_evidence_retries(now_utc=now)
            }
            if int(retry["retry_event_id"]) not in still_due:
                self._finish(
                    retry,token,attempt,now=now,event_type="superseded",
                    safe_code="retry_event_no_longer_current",terminal=True,
                )
                counts["skipped"] += 1
                continue
            candidate = self.registry.get_candidate(provider_id)
            allowed = self.registry.eligible_providers(purpose="live_capture", now_utc=now)
            expected_url = None
            if candidate:
                expected_url = (
                    candidate.get("official_api_documentation")
                    if kind == "api_documentation" else candidate.get("terms_reference")
                )
            if (provider_id not in allowed or not candidate
                    or candidate.get("current_decision") != "approved"
                    or retry["evidence_url"] != expected_url):
                self._finish(
                    retry,token,attempt,now=now,event_type="dispatch_blocked",
                    safe_code="provider_permission_or_evidence_gate_failed",terminal=True,
                )
                counts["blocked"] += 1
                continue
            try:
                transport = self.dispatch(dict(retry))
                result = self.registry.record_evidence_transport_result(
                    provider_id,evidence_kind=kind,transport=transport,checked_at_utc=now,
                )
                state = result.get("retry_state")
                if state == "completed":
                    event_type, code, terminal, counter = "completed","evidence_verified",True,"completed"
                elif state == "scheduled":
                    event_type, code, terminal, counter = "rescheduled","transient_retry_scheduled",False,"rescheduled"
                else:
                    event_type, code, terminal, counter = "blocked","evidence_or_transport_blocked",True,"blocked"
                self._finish(
                    retry,token,attempt,now=self.clock(),event_type=event_type,
                    safe_code=code,terminal=terminal,
                )
                counts[counter] += 1
            except Exception:
                # Exception text is deliberately discarded; failures require review.
                self._finish(
                    retry,token,attempt,now=self.clock(),event_type="worker_error",
                    safe_code="worker_dispatch_or_persistence_error",terminal=True,
                )
                counts["blocked"] += 1
        return counts

    def history(self, retry_event_id: int | None = None) -> tuple[dict, ...]:
        with closing(self._connect()) as db:
            if retry_event_id is None:
                rows = db.execute(
                    "SELECT * FROM evidence_retry_worker_events ORDER BY event_id"
                ).fetchall()
            else:
                rows = db.execute(
                    "SELECT * FROM evidence_retry_worker_events WHERE retry_event_id=? ORDER BY event_id",
                    (retry_event_id,),
                ).fetchall()
        return tuple(dict(row) for row in rows)
