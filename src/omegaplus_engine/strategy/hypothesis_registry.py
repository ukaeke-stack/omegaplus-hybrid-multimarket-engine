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


class ApprovalAuthorizationError(ValueError):
    """Execution was not authorized by the current approval event."""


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
        # Older persisted databases have a CHECK constraint that predates revocation.
        # Rebuild only that event table while preserving every immutable event row.
        table = self._connection.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'research_hypothesis_events'"
        ).fetchone()
        if table is not None and "'approval_revoked'" not in (table["sql"] or ""):
            self._connection.execute("PRAGMA foreign_keys = OFF")
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                for trigger in (
                    "research_hypothesis_events_no_update",
                    "research_hypothesis_events_no_delete",
                ):
                    self._connection.execute(f"DROP TRIGGER IF EXISTS {trigger}")
                self._connection.execute("DROP INDEX IF EXISTS idx_research_hypothesis_events_order")
                self._connection.execute(
                    "ALTER TABLE research_hypothesis_events RENAME TO research_hypothesis_events_legacy"
                )
                self._connection.execute("""
                    CREATE TABLE research_hypothesis_events (
                        event_id TEXT PRIMARY KEY,
                        hypothesis_id TEXT NOT NULL REFERENCES research_hypotheses(hypothesis_id),
                        status TEXT NOT NULL CHECK(status IN (
                            'awaiting_research_review','approved_for_validation','rejected','approval_revoked'
                        )),
                        actor TEXT NOT NULL,
                        note TEXT NOT NULL,
                        occurred_at_utc TEXT NOT NULL
                    )
                """)
                self._connection.execute("""
                    INSERT INTO research_hypothesis_events
                    (event_id, hypothesis_id, status, actor, note, occurred_at_utc)
                    SELECT event_id, hypothesis_id, status, actor, note, occurred_at_utc
                    FROM research_hypothesis_events_legacy
                """)
                self._connection.execute("DROP TABLE research_hypothesis_events_legacy")
                self._connection.execute("COMMIT")
            except Exception:
                self._connection.execute("ROLLBACK")
                raise
            finally:
                self._connection.execute("PRAGMA foreign_keys = ON")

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
        """)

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
        """Append a human revocation; never rewrite the original approval event."""
        if not isinstance(actor, str) or not actor.strip() or actor.strip().casefold() == "system":
            raise ValueError("approval revocation requires an explicitly named human actor")
        if not isinstance(note, str) or not note.strip():
            raise ValueError("revocation note must be non-empty")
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
                if row["status"] != "approved_for_validation":
                    raise ValueError("only currently approved hypotheses can be revoked")
                if occurred < row["occurred_at_utc"]:
                    raise ValueError("event timestamps must be non-decreasing")
                event_id = self._append_event(
                    hypothesis_id, "approval_revoked", actor.strip(), note.strip(), occurred
                )
                self._connection.execute("COMMIT")
                return event_id
            except Exception:
                self._connection.execute("ROLLBACK")
                raise

    def execute_if_current_approval(self, hypothesis_id: str, approval_event_id: str, callback):
        """Serialize approval authorization with revocation across SQLite connections.

        The callback runs while a write transaction is held. A concurrent
        revocation must wait and therefore linearizes either before authorization
        (causing rejection) or after the callback commits. Keep callbacks bounded:
        they must not call back into this registry or perform external side effects.
        """
        if not callable(callback):
            raise ValueError("callback must be callable")
        with self._lock:
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                row = self._connection.execute(
                    "SELECT event_id, status FROM research_hypothesis_events "
                    "WHERE hypothesis_id = ? ORDER BY rowid DESC LIMIT 1",
                    (hypothesis_id,),
                ).fetchone()
                if (row is None or row["status"] != "approved_for_validation"
                        or row["event_id"] != approval_event_id):
                    raise ApprovalAuthorizationError("current human approval is required for execution")
                result = callback()
                latest = self._connection.execute(
                    "SELECT event_id, status FROM research_hypothesis_events "
                    "WHERE hypothesis_id = ? ORDER BY rowid DESC LIMIT 1",
                    (hypothesis_id,),
                ).fetchone()
                if (latest is None or latest["status"] != "approved_for_validation"
                        or latest["event_id"] != approval_event_id):
                    raise ApprovalAuthorizationError("approval changed during execution")
                self._connection.execute("COMMIT")
                return result
            except Exception:
                self._connection.execute("ROLLBACK")
                raise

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
