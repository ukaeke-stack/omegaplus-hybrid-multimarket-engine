"""Append-only SQLite persistence for research hypothesis proposals and reviews."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import threading
from typing import Any

_ALLOWED_DECISIONS = {"approved_for_validation", "rejected"}


def _utc(value: datetime | None) -> str:
    stamp = value or datetime.now(timezone.utc)
    if not isinstance(stamp, datetime) or stamp.tzinfo is None or stamp.utcoffset() is None:
        raise ValueError("event timestamp must be timezone-aware")
    return stamp.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _hash(value: Any) -> str:
    return hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()


class ResearchHypothesisRegistry:
    """Persist proposal records and human decisions without editing history."""
    def __init__(self, database: str | Path = ":memory:") -> None:
        self._connection = sqlite3.connect(str(database), check_same_thread=False, isolation_level=None)
        self._connection.row_factory = sqlite3.Row
        self._connection.execute("PRAGMA foreign_keys = ON")
        self._lock = threading.RLock()
        self._initialize()

    def _initialize(self) -> None:
        self._connection.executescript("""
            CREATE TABLE IF NOT EXISTS research_hypotheses (
                hypothesis_id TEXT PRIMARY KEY,
                hypothesis_fingerprint TEXT NOT NULL UNIQUE,
                proposal_json TEXT NOT NULL,
                created_at_utc TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS research_hypothesis_events (
                event_id TEXT PRIMARY KEY,
                hypothesis_id TEXT NOT NULL REFERENCES research_hypotheses(hypothesis_id),
                status TEXT NOT NULL CHECK(status IN ('awaiting_research_review','approved_for_validation','rejected','approval_revoked')),
                actor TEXT NOT NULL,
                note TEXT NOT NULL,
                occurred_at_utc TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_research_hypothesis_events_order
                ON research_hypothesis_events(hypothesis_id, occurred_at_utc, event_id);
            CREATE TRIGGER IF NOT EXISTS research_hypotheses_no_update
                BEFORE UPDATE ON research_hypotheses
                BEGIN SELECT RAISE(ABORT, 'hypothesis proposals are immutable'); END;
            CREATE TRIGGER IF NOT EXISTS research_hypotheses_no_delete
                BEFORE DELETE ON research_hypotheses
                BEGIN SELECT RAISE(ABORT, 'hypothesis proposals are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS research_hypothesis_events_no_update
                BEFORE UPDATE ON research_hypothesis_events
                BEGIN SELECT RAISE(ABORT, 'hypothesis events are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS research_hypothesis_events_no_delete
                BEFORE DELETE ON research_hypothesis_events
                BEGIN SELECT RAISE(ABORT, 'hypothesis events are append-only'); END;
            CREATE TABLE IF NOT EXISTS research_hypothesis_executions (
                execution_id TEXT PRIMARY KEY,
                hypothesis_id TEXT NOT NULL REFERENCES research_hypotheses(hypothesis_id),
                approval_event_id TEXT NOT NULL REFERENCES research_hypothesis_events(event_id),
                started_at_utc TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_hypothesis_executions_order
                ON research_hypothesis_executions(hypothesis_id, started_at_utc, execution_id);
            CREATE TRIGGER IF NOT EXISTS research_hypothesis_executions_no_update
                BEFORE UPDATE ON research_hypothesis_executions
                BEGIN SELECT RAISE(ABORT, 'hypothesis execution events are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS research_hypothesis_executions_no_delete
                BEFORE DELETE ON research_hypothesis_executions
                BEGIN SELECT RAISE(ABORT, 'hypothesis execution events are append-only'); END;
            CREATE TABLE IF NOT EXISTS research_hypothesis_execution_queue_links (
                execution_id TEXT PRIMARY KEY REFERENCES research_hypothesis_executions(execution_id),
                job_id TEXT NOT NULL,
                linked_at_utc TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_hypothesis_execution_queue_job
                ON research_hypothesis_execution_queue_links(job_id);
            CREATE TRIGGER IF NOT EXISTS research_hypothesis_execution_queue_links_no_update
                BEFORE UPDATE ON research_hypothesis_execution_queue_links
                BEGIN SELECT RAISE(ABORT, 'execution queue links are immutable'); END;
            CREATE TRIGGER IF NOT EXISTS research_hypothesis_execution_queue_links_no_delete
                BEFORE DELETE ON research_hypothesis_execution_queue_links
                BEGIN SELECT RAISE(ABORT, 'execution queue links are immutable'); END;
            CREATE TABLE IF NOT EXISTS research_hypothesis_execution_recovery_reviews (
                review_id TEXT PRIMARY KEY,
                execution_id TEXT NOT NULL UNIQUE REFERENCES research_hypothesis_executions(execution_id),
                decision TEXT NOT NULL CHECK(decision IN ('safe_to_retry','outcome_unknown')),
                reviewer TEXT NOT NULL,
                note TEXT NOT NULL,
                reviewed_at_utc TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_execution_recovery_reviews_job
                ON research_hypothesis_execution_recovery_reviews(execution_id);
            CREATE TRIGGER IF NOT EXISTS execution_recovery_reviews_no_update
                BEFORE UPDATE ON research_hypothesis_execution_recovery_reviews
                BEGIN SELECT RAISE(ABORT, 'execution recovery reviews are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS execution_recovery_reviews_no_delete
                BEFORE DELETE ON research_hypothesis_execution_recovery_reviews
                BEGIN SELECT RAISE(ABORT, 'execution recovery reviews are append-only'); END;
            CREATE TABLE IF NOT EXISTS research_hypothesis_execution_events (
                event_id TEXT PRIMARY KEY,
                execution_id TEXT NOT NULL REFERENCES research_hypothesis_executions(execution_id),
                event_type TEXT NOT NULL CHECK(event_type IN ('started','completed','failed')),
                occurred_at_utc TEXT NOT NULL,
                note TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_hypothesis_execution_events_order
                ON research_hypothesis_execution_events(execution_id, occurred_at_utc, event_id);
            CREATE TRIGGER IF NOT EXISTS research_hypothesis_execution_events_no_update
                BEFORE UPDATE ON research_hypothesis_execution_events
                BEGIN SELECT RAISE(ABORT, 'execution lifecycle events are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS research_hypothesis_execution_events_no_delete
                BEFORE DELETE ON research_hypothesis_execution_events
                BEGIN SELECT RAISE(ABORT, 'execution lifecycle events are append-only'); END;
        """)
        self._migrate_revocation_status()

    def _migrate_revocation_status(self) -> None:
        row = self._connection.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='research_hypothesis_events'"
        ).fetchone()
        if row is None or "approval_revoked" in row["sql"]:
            return
        with self._lock:
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                self._connection.execute("DROP TRIGGER IF EXISTS research_hypothesis_events_no_update")
                self._connection.execute("DROP TRIGGER IF EXISTS research_hypothesis_events_no_delete")
                self._connection.execute("DROP INDEX IF EXISTS idx_research_hypothesis_events_order")
                self._connection.execute("""CREATE TABLE research_hypothesis_events_new (
                    event_id TEXT PRIMARY KEY,
                    hypothesis_id TEXT NOT NULL REFERENCES research_hypotheses(hypothesis_id),
                    status TEXT NOT NULL CHECK(status IN ('awaiting_research_review','approved_for_validation','rejected','approval_revoked')),
                    actor TEXT NOT NULL, note TEXT NOT NULL, occurred_at_utc TEXT NOT NULL
                )""")
                self._connection.execute("""INSERT INTO research_hypothesis_events_new
                    (rowid,event_id,hypothesis_id,status,actor,note,occurred_at_utc)
                    SELECT rowid,event_id,hypothesis_id,status,actor,note,occurred_at_utc
                    FROM research_hypothesis_events ORDER BY rowid""")
                self._connection.execute("DROP TABLE research_hypothesis_events")
                self._connection.execute("ALTER TABLE research_hypothesis_events_new RENAME TO research_hypothesis_events")
                self._connection.execute("CREATE INDEX idx_research_hypothesis_events_order ON research_hypothesis_events(hypothesis_id, occurred_at_utc, event_id)")
                self._connection.execute("""CREATE TRIGGER research_hypothesis_events_no_update BEFORE UPDATE ON research_hypothesis_events BEGIN SELECT RAISE(ABORT, 'hypothesis events are append-only'); END""")
                self._connection.execute("""CREATE TRIGGER research_hypothesis_events_no_delete BEFORE DELETE ON research_hypothesis_events BEGIN SELECT RAISE(ABORT, 'hypothesis events are append-only'); END""")
                self._connection.execute("COMMIT")
            except Exception:
                self._connection.execute("ROLLBACK")
                raise

    def close(self) -> None:
        with self._lock:
            self._connection.close()

    def enqueue_with_status(self, proposal: dict, *, created_at_utc: datetime | None = None) -> tuple[str, bool]:
        if not isinstance(proposal, dict):
            raise ValueError("proposal must be a dictionary")
        required = ("hypothesis_id", "hypothesis_fingerprint", "market_id", "candidate_id",
                    "benchmark_id", "evidence_fingerprint")
        if any(not isinstance(proposal.get(key), str) or not proposal[key].strip() for key in required):
            raise ValueError("proposal lacks stable identity fields")
        if proposal.get("status") != "awaiting_research_review":
            raise ValueError("new proposals must await research review")
        if proposal.get("candidate_modified") is not False or proposal.get("experiment_created") is not False:
            raise ValueError("proposal contains a forbidden side effect")
        if proposal.get("promotion_eligible") is not False or proposal.get("deployment_authorized") is not False:
            raise ValueError("proposal contains an unsafe authorization flag")
        expected = _hash({
            "market_id": proposal["market_id"],
            "candidate_id": proposal["candidate_id"],
            "benchmark_id": proposal["benchmark_id"],
            "evidence_fingerprint": proposal["evidence_fingerprint"],
        })
        if proposal["hypothesis_fingerprint"] != expected or proposal["hypothesis_id"] != "hypothesis_" + expected[:24]:
            raise ValueError("hypothesis identity fingerprint mismatch")
        encoded = _canonical(proposal)
        created = _utc(created_at_utc)
        with self._lock:
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                row = self._connection.execute(
                    "SELECT hypothesis_id, proposal_json FROM research_hypotheses WHERE hypothesis_fingerprint = ?",
                    (expected,),
                ).fetchone()
                if row is not None:
                    if row["proposal_json"] != encoded:
                        raise ValueError("hypothesis fingerprint collision with different proposal")
                    self._connection.execute("COMMIT")
                    return row["hypothesis_id"], False
                self._connection.execute(
                    "INSERT INTO research_hypotheses VALUES (?, ?, ?, ?)",
                    (proposal["hypothesis_id"], expected, encoded, created),
                )
                self._append_event(proposal["hypothesis_id"], "awaiting_research_review",
                                   "system", "proposal persisted", created)
                self._connection.execute("COMMIT")
                return proposal["hypothesis_id"], True
            except Exception:
                self._connection.execute("ROLLBACK")
                raise

    def enqueue(self, proposal: dict, *, created_at_utc: datetime | None = None) -> str:
        hypothesis_id, _inserted = self.enqueue_with_status(proposal, created_at_utc=created_at_utc)
        return hypothesis_id

    def record_review(self, hypothesis_id: str, decision: str, *, actor: str, note: str,
                      occurred_at_utc: datetime | None = None) -> str:
        if decision not in _ALLOWED_DECISIONS:
            raise ValueError("decision must be approved_for_validation or rejected")
        if not isinstance(actor, str) or not actor.strip() or actor.strip().casefold() == "system":
            raise ValueError("review requires an explicitly named human actor")
        if not isinstance(note, str) or not note.strip():
            raise ValueError("review note must be non-empty")
        occurred = _utc(occurred_at_utc)
        with self._lock:
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                row = self._connection.execute(
                    "SELECT status, occurred_at_utc FROM research_hypothesis_events "
                    "WHERE hypothesis_id = ? ORDER BY rowid DESC LIMIT 1", (hypothesis_id,),
                ).fetchone()
                if row is None:
                    exists = self._connection.execute(
                        "SELECT 1 FROM research_hypotheses WHERE hypothesis_id = ?", (hypothesis_id,)
                    ).fetchone()
                    if exists is None:
                        raise KeyError(f"unknown hypothesis_id: {hypothesis_id}")
                    raise ValueError("hypothesis has no lifecycle event")
                if row["status"] != "awaiting_research_review":
                    raise ValueError("only hypotheses awaiting review can receive a decision")
                if occurred < row["occurred_at_utc"]:
                    raise ValueError("event timestamps must be non-decreasing")
                event_id = self._append_event(hypothesis_id, decision, actor.strip(), note.strip(), occurred)
                self._connection.execute("COMMIT")
                return event_id
            except Exception:
                self._connection.execute("ROLLBACK")
                raise

    def revoke_approval(self, hypothesis_id: str, *, actor: str, note: str,
                        occurred_at_utc: datetime | None = None) -> str:
        """Append a human revocation event without editing the original approval."""
        if not isinstance(actor, str) or not actor.strip() or actor.strip().casefold() == "system":
            raise ValueError("approval revocation requires an explicitly named human actor")
        if not isinstance(note, str) or not note.strip():
            raise ValueError("revocation note must be non-empty")
        occurred = _utc(occurred_at_utc)
        with self._lock:
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                row = self._connection.execute(
                    "SELECT status, occurred_at_utc FROM research_hypothesis_events WHERE hypothesis_id = ? ORDER BY rowid DESC LIMIT 1",
                    (hypothesis_id,),
                ).fetchone()
                if row is None:
                    exists = self._connection.execute("SELECT 1 FROM research_hypotheses WHERE hypothesis_id = ?", (hypothesis_id,)).fetchone()
                    if exists is None:
                        raise KeyError(f"unknown hypothesis_id: {hypothesis_id}")
                    raise ValueError("hypothesis has no lifecycle event")
                if row["status"] != "approved_for_validation":
                    raise ValueError("only currently approved hypotheses can have approval revoked")
                if occurred < row["occurred_at_utc"]:
                    raise ValueError("event timestamps must be non-decreasing")
                event_id = self._append_event(hypothesis_id, "approval_revoked", actor.strip(), note.strip(), occurred)
                self._connection.execute("COMMIT")
                return event_id
            except Exception:
                self._connection.execute("ROLLBACK")
                raise

    def authorize_execution(self, hypothesis_id: str, approval_event_id: str) -> str:
        """Atomically record execution start only while the exact approval is current.

        The write transaction serializes this authorization point against approval
        revocation, so a revocation committed first always blocks execution.
        """
        if not isinstance(approval_event_id, str) or not approval_event_id.strip():
            raise ValueError("approval_event_id must be non-empty")
        import uuid
        started = _utc(None)
        with self._lock:
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                latest = self._connection.execute(
                    "SELECT event_id, status FROM research_hypothesis_events "
                    "WHERE hypothesis_id = ? ORDER BY rowid DESC LIMIT 1",
                    (hypothesis_id,),
                ).fetchone()
                if latest is None:
                    exists = self._connection.execute(
                        "SELECT 1 FROM research_hypotheses WHERE hypothesis_id = ?",
                        (hypothesis_id,),
                    ).fetchone()
                    if exists is None:
                        raise KeyError(f"unknown hypothesis_id: {hypothesis_id}")
                    raise ValueError("hypothesis has no lifecycle event")
                if latest["status"] == "approval_revoked":
                    raise ValueError("hypothesis approval has been revoked")
                if latest["status"] != "approved_for_validation":
                    raise ValueError("hypothesis is not currently approved for validation")
                if latest["event_id"] != approval_event_id:
                    raise ValueError("execution approval does not match the current approval event")
                execution_id = "hyp_exec_" + uuid.uuid4().hex
                self._connection.execute(
                    "INSERT INTO research_hypothesis_executions VALUES (?, ?, ?, ?)",
                    (execution_id, hypothesis_id, approval_event_id, started),
                )
                self._connection.execute(
                    "INSERT INTO research_hypothesis_execution_events VALUES (?, ?, 'started', ?, ?)",
                    ("hyp_exec_event_" + uuid.uuid4().hex, execution_id, started, ""),
                )
                self._connection.execute("COMMIT")
                return execution_id
            except Exception:
                self._connection.execute("ROLLBACK")
                raise

    def finish_execution(self, execution_id: str, outcome: str, *, note: str = "") -> str:
        """Append one terminal outcome; an execution may finish only once."""
        if outcome not in {"completed", "failed"}:
            raise ValueError("outcome must be completed or failed")
        if not isinstance(note, str):
            raise ValueError("note must be a string")
        occurred = _utc(None)
        import uuid
        with self._lock:
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                exists = self._connection.execute(
                    "SELECT 1 FROM research_hypothesis_executions WHERE execution_id = ?",
                    (execution_id,),
                ).fetchone()
                if exists is None:
                    raise KeyError(f"unknown execution_id: {execution_id}")
                latest = self._connection.execute(
                    "SELECT event_type FROM research_hypothesis_execution_events "
                    "WHERE execution_id = ? ORDER BY rowid DESC LIMIT 1",
                    (execution_id,),
                ).fetchone()
                if latest is None or latest["event_type"] != "started":
                    raise ValueError("execution already has a terminal lifecycle event")
                recovery = self._connection.execute(
                    "SELECT decision FROM research_hypothesis_execution_recovery_reviews "
                    "WHERE execution_id = ?", (execution_id,),
                ).fetchone()
                if recovery is not None and recovery["decision"] == "safe_to_retry":
                    raise ValueError("execution was explicitly cleared for retry; late completion is rejected")
                event_id = "hyp_exec_event_" + uuid.uuid4().hex
                self._connection.execute(
                    "INSERT INTO research_hypothesis_execution_events VALUES (?, ?, ?, ?, ?)",
                    (event_id, execution_id, outcome, occurred, note.strip()),
                )
                self._connection.execute("COMMIT")
                return event_id
            except Exception:
                self._connection.execute("ROLLBACK")
                raise

    def record_recovery_review(
        self, execution_id: str, decision: str, *, reviewer: str, note: str,
        queue, reviewed_at_utc: datetime | None = None,
    ) -> str:
        """Append one human decision after the linked durable queue lease expires."""
        from omegaplus_engine.strategy.research_job_queue import ResearchJobQueue
        if not isinstance(queue, ResearchJobQueue):
            raise ValueError("recovery review requires the linked ResearchJobQueue")
        if decision not in {"safe_to_retry", "outcome_unknown"}:
            raise ValueError("decision must be safe_to_retry or outcome_unknown")
        if not isinstance(reviewer, str) or not reviewer.strip() or reviewer.strip().casefold() == "system":
            raise ValueError("recovery review requires a named human reviewer")
        if not isinstance(note, str) or not note.strip():
            raise ValueError("recovery review note must be non-empty")
        occurred = _utc(reviewed_at_utc)
        import uuid
        with self._lock:
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                execution = self._connection.execute(
                    "SELECT 1 FROM research_hypothesis_executions WHERE execution_id = ?",
                    (execution_id,),
                ).fetchone()
                if execution is None:
                    raise KeyError(f"unknown execution_id: {execution_id}")
                linked = self._connection.execute(
                    "SELECT job_id FROM research_hypothesis_execution_queue_links WHERE execution_id = ?",
                    (execution_id,),
                ).fetchone()
                if linked is None:
                    raise ValueError("recovery review requires an execution linked to a durable queue job")
                job = queue.get_job(linked["job_id"])
                lease_expiry = job.get("lease_expires_utc")
                if (job.get("status") != "running" or not isinstance(lease_expiry, str)
                        or datetime.fromisoformat(lease_expiry.replace("Z", "+00:00"))
                        > datetime.fromisoformat(occurred.replace("Z", "+00:00"))):
                    raise ValueError("recovery review is allowed only after the linked running job lease expires")
                latest = self._connection.execute(
                    "SELECT event_type, occurred_at_utc FROM research_hypothesis_execution_events "
                    "WHERE execution_id = ? ORDER BY rowid DESC LIMIT 1", (execution_id,),
                ).fetchone()
                if latest is None or latest["event_type"] != "started":
                    raise ValueError("only unresolved executions can receive recovery review")
                if occurred < latest["occurred_at_utc"]:
                    raise ValueError("recovery review timestamp predates execution start")
                review_id = "hyp_recovery_" + uuid.uuid4().hex
                self._connection.execute(
                    "INSERT INTO research_hypothesis_execution_recovery_reviews "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (review_id, execution_id, decision, reviewer.strip(), note.strip(), occurred),
                )
                self._connection.execute("COMMIT")
                return review_id
            except Exception:
                self._connection.execute("ROLLBACK")
                raise

    def list_recovery_reviews(self, execution_id: str) -> list[dict]:
        """Read immutable human recovery decisions for one execution."""
        with self._lock:
            exists = self._connection.execute(
                "SELECT 1 FROM research_hypothesis_executions WHERE execution_id = ?",
                (execution_id,),
            ).fetchone()
            if exists is None:
                raise KeyError(f"unknown execution_id: {execution_id}")
            rows = self._connection.execute(
                "SELECT review_id, execution_id, decision, reviewer, note, reviewed_at_utc "
                "FROM research_hypothesis_execution_recovery_reviews "
                "WHERE execution_id = ? ORDER BY rowid", (execution_id,),
            ).fetchall()
            return [dict(row) for row in rows]

    def allow_expired_job_retry(self, expired_job: dict) -> bool:
        """Fail closed when any linked approved execution remains unresolved."""
        if not isinstance(expired_job, dict) or not isinstance(expired_job.get("job_id"), str):
            return False
        job_id = expired_job["job_id"]
        with self._lock:
            rows = self._connection.execute(
                "SELECT x.execution_id FROM research_hypothesis_executions x "
                "JOIN research_hypothesis_execution_queue_links l ON l.execution_id = x.execution_id "
                "WHERE l.job_id = ? ORDER BY x.started_at_utc, x.execution_id",
                (job_id,),
            ).fetchall()
            for row in rows:
                latest = self._connection.execute(
                    "SELECT event_type FROM research_hypothesis_execution_events "
                    "WHERE execution_id = ? ORDER BY rowid DESC LIMIT 1",
                    (row["execution_id"],),
                ).fetchone()
                if latest is not None and latest["event_type"] == "started":
                    review = self._connection.execute(
                        "SELECT decision FROM research_hypothesis_execution_recovery_reviews "
                        "WHERE execution_id = ?", (row["execution_id"],),
                    ).fetchone()
                    if review is None or review["decision"] != "safe_to_retry":
                        return False
            return True

    def list_execution_events(self, execution_id: str) -> list[dict]:
        """Read the append-only lifecycle timeline for one execution."""
        with self._lock:
            exists = self._connection.execute(
                "SELECT 1 FROM research_hypothesis_executions WHERE execution_id = ?",
                (execution_id,),
            ).fetchone()
            if exists is None:
                raise KeyError(f"unknown execution_id: {execution_id}")
            rows = self._connection.execute(
                "SELECT event_id, execution_id, event_type, occurred_at_utc, note "
                "FROM research_hypothesis_execution_events WHERE execution_id = ? ORDER BY rowid",
                (execution_id,),
            ).fetchall()
            return [dict(row) for row in rows]

    def link_execution_job(self, execution_id: str, job_id: str) -> None:
        """Bind an execution to its durable queue job exactly once."""
        if not isinstance(job_id, str) or not job_id.strip():
            raise ValueError("job_id must be non-empty")
        with self._lock:
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                exists = self._connection.execute(
                    "SELECT 1 FROM research_hypothesis_executions WHERE execution_id = ?",
                    (execution_id,),
                ).fetchone()
                if exists is None:
                    raise KeyError(f"unknown execution_id: {execution_id}")
                self._connection.execute(
                    "INSERT INTO research_hypothesis_execution_queue_links VALUES (?, ?, ?)",
                    (execution_id, job_id, _utc(None)),
                )
                self._connection.execute("COMMIT")
            except Exception:
                self._connection.execute("ROLLBACK")
                raise

    def reconcile_executions(self, queue=None) -> list[dict]:
        """Compare execution lifecycle with current durable queue state when supplied."""
        with self._lock:
            rows = self._connection.execute(
                "SELECT x.execution_id, x.hypothesis_id, x.approval_event_id, x.started_at_utc, "
                "l.job_id, e.event_type AS latest_event_type FROM research_hypothesis_executions x "
                "LEFT JOIN research_hypothesis_execution_queue_links l ON l.execution_id = x.execution_id "
                "LEFT JOIN research_hypothesis_execution_events e ON e.rowid = ("
                "SELECT MAX(e2.rowid) FROM research_hypothesis_execution_events e2 "
                "WHERE e2.execution_id = x.execution_id) "
                "ORDER BY x.started_at_utc, x.execution_id"
            ).fetchall()
        reconciled = []
        for row in rows:
            item = dict(row)
            lifecycle = row["latest_event_type"] if row["latest_event_type"] in {"completed", "failed"} else "unresolved"
            item["lifecycle_status"] = lifecycle
            if queue is not None and row["job_id"] is not None:
                try:
                    job = queue.get_job(row["job_id"])
                except KeyError:
                    item["queue_status"] = "missing"
                    item["reconciliation_status"] = "queue_job_missing"
                else:
                    queue_status = job["status"]
                    item["queue_status"] = queue_status
                    if lifecycle == "completed":
                        consistency = (
                            "consistent_completed" if queue_status == "completed"
                            else "execution_completed_queue_" + queue_status
                        )
                    elif lifecycle == "failed":
                        if queue_status == "failed":
                            consistency = "consistent_failed"
                        elif queue_status in {"queued", "leased"}:
                            consistency = "execution_failed_queue_retry_pending"
                        elif queue_status == "completed":
                            consistency = "queue_completed_after_execution_failed"
                        else:
                            consistency = "execution_failed_queue_" + queue_status
                    elif queue_status == "completed":
                        consistency = "queue_completed_execution_unresolved"
                    else:
                        consistency = "execution_unresolved_queue_" + queue_status
                    item["reconciliation_status"] = consistency
            elif queue is not None:
                item["queue_status"] = "unlinked"
                item["reconciliation_status"] = "missing_queue_link"
            reconciled.append(item)
        return reconciled

    def list_executions(self, hypothesis_id: str | None = None) -> list[dict]:
        """Return immutable execution-start audit records in deterministic order."""
        with self._lock:
            if hypothesis_id is not None:
                exists = self._connection.execute(
                    "SELECT 1 FROM research_hypotheses WHERE hypothesis_id = ?",
                    (hypothesis_id,),
                ).fetchone()
                if exists is None:
                    raise KeyError(f"unknown hypothesis_id: {hypothesis_id}")
                rows = self._connection.execute(
                    "SELECT execution_id, hypothesis_id, approval_event_id, started_at_utc "
                    "FROM research_hypothesis_executions WHERE hypothesis_id = ? "
                    "ORDER BY started_at_utc, execution_id",
                    (hypothesis_id,),
                ).fetchall()
            else:
                rows = self._connection.execute(
                    "SELECT execution_id, hypothesis_id, approval_event_id, started_at_utc "
                    "FROM research_hypothesis_executions ORDER BY started_at_utc, execution_id"
                ).fetchall()
            return [dict(row) for row in rows]

    def get(self, hypothesis_id: str) -> dict:
        with self._lock:
            proposal = self._connection.execute(
                "SELECT proposal_json, created_at_utc FROM research_hypotheses WHERE hypothesis_id = ?",
                (hypothesis_id,),
            ).fetchone()
            if proposal is None:
                raise KeyError(f"unknown hypothesis_id: {hypothesis_id}")
            events = self._connection.execute(
                "SELECT event_id, status, actor, note, occurred_at_utc FROM research_hypothesis_events "
                "WHERE hypothesis_id = ? ORDER BY rowid", (hypothesis_id,),
            ).fetchall()
            return {
                "proposal": json.loads(proposal["proposal_json"]),
                "created_at_utc": proposal["created_at_utc"],
                "current_status": events[-1]["status"],
                "events": [dict(event) for event in events],
            }

    def list_hypotheses(self, *, status: str | None = None) -> list[dict]:
        with self._lock:
            rows = self._connection.execute(
                "SELECT h.hypothesis_id FROM research_hypotheses h "
                "JOIN research_hypothesis_events e ON e.hypothesis_id = h.hypothesis_id "
                "WHERE e.rowid = (SELECT MAX(e2.rowid) FROM research_hypothesis_events e2 "
                "WHERE e2.hypothesis_id = h.hypothesis_id) ORDER BY h.created_at_utc, h.hypothesis_id"
            ).fetchall()
            results = [self.get(row["hypothesis_id"]) for row in rows]
            return [item for item in results if status is None or item["current_status"] == status]

    def _append_event(self, hypothesis_id: str, status: str, actor: str, note: str, occurred: str) -> str:
        event_id = "hyp_event_" + _hash({
            "hypothesis_id": hypothesis_id, "status": status, "actor": actor,
            "note": note, "occurred_at_utc": occurred,
        })[:24]
        self._connection.execute(
            "INSERT INTO research_hypothesis_events VALUES (?, ?, ?, ?, ?, ?)",
            (event_id, hypothesis_id, status, actor, note, occurred),
        )
        return event_id
