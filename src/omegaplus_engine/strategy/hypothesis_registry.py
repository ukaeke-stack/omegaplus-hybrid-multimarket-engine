"""Append-only SQLite persistence for research hypothesis proposals and reviews."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import threading
from typing import Any, Mapping

_ALLOWED_DECISIONS = {"approved_for_validation", "rejected"}


def _utc(value: datetime | None) -> str:
    stamp = value or datetime.now(timezone.utc)
    if not isinstance(stamp, datetime) or stamp.tzinfo is None or stamp.utcoffset() is None:
        raise ValueError("event timestamp must be timezone-aware")
    return stamp.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _parse_utc(value: str) -> datetime:
    """Parse stored ISO-8601 timestamps before chronological comparisons."""
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, TypeError, ValueError) as exc:
        raise ValueError("stored event timestamp is not valid ISO-8601") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("stored event timestamp must be timezone-aware")
    return parsed.astimezone(timezone.utc)


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _hash(value: Any) -> str:
    return hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()


class ApprovalAuthorizationError(ValueError):
    """A research action is not authorized by the current approval policy."""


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
        """)
        self._migrate_revocation_status()
        # Create the dependent policy table only after any legacy event-table
        # rebuild, so SQLite never leaves its foreign key pointing at the
        # temporary legacy table during migration.
        self._connection.executescript("""
            CREATE TABLE IF NOT EXISTS research_approval_expiry_policies (
                approval_event_id TEXT PRIMARY KEY REFERENCES research_hypothesis_events(event_id),
                policy_type TEXT NOT NULL CHECK(policy_type IN ('no_expiry','expires_at')),
                expires_at_utc TEXT,
                recorded_at_utc TEXT NOT NULL,
                CHECK(
                    (policy_type = 'no_expiry' AND expires_at_utc IS NULL)
                    OR (policy_type = 'expires_at' AND expires_at_utc IS NOT NULL)
                )
            );
            CREATE TRIGGER IF NOT EXISTS research_approval_expiry_policies_no_update
                BEFORE UPDATE ON research_approval_expiry_policies
                BEGIN SELECT RAISE(ABORT, 'approval expiry policies are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS research_approval_expiry_policies_no_delete
                BEFORE DELETE ON research_approval_expiry_policies
                BEGIN SELECT RAISE(ABORT, 'approval expiry policies are append-only'); END;
        """)

        self._connection.executescript("""
            CREATE TABLE IF NOT EXISTS research_hypothesis_results (
                result_id TEXT PRIMARY KEY,
                hypothesis_id TEXT NOT NULL REFERENCES research_hypotheses(hypothesis_id),
                approval_event_id TEXT NOT NULL REFERENCES research_hypothesis_events(event_id),
                result_fingerprint TEXT NOT NULL,
                result_json TEXT NOT NULL,
                accepted_at_utc TEXT NOT NULL,
                UNIQUE(hypothesis_id, approval_event_id)
            );
            CREATE TRIGGER IF NOT EXISTS research_hypothesis_results_no_update
                BEFORE UPDATE ON research_hypothesis_results
                BEGIN SELECT RAISE(ABORT, 'accepted research results are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS research_hypothesis_results_no_delete
                BEFORE DELETE ON research_hypothesis_results
                BEGIN SELECT RAISE(ABORT, 'accepted research results are append-only'); END;
        """)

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
                      occurred_at_utc: datetime | None = None,
                      expires_at_utc: datetime | None = None) -> str:
        if decision not in _ALLOWED_DECISIONS:
            raise ValueError("decision must be approved_for_validation or rejected")
        if not isinstance(actor, str) or not actor.strip() or actor.strip().casefold() == "system":
            raise ValueError("review requires an explicitly named human actor")
        if not isinstance(note, str) or not note.strip():
            raise ValueError("review note must be non-empty")
        occurred = _utc(occurred_at_utc)
        expiry = _utc(expires_at_utc) if expires_at_utc is not None else None
        if decision == "approved_for_validation" and expiry is not None:
            if datetime.fromisoformat(expiry.replace("Z", "+00:00")) <= datetime.fromisoformat(occurred.replace("Z", "+00:00")):
                raise ValueError("approval expiry must be later than its approval timestamp")
        elif decision != "approved_for_validation" and expiry is not None:
            raise ValueError("expiry policy applies only to approval decisions")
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
                if decision == "approved_for_validation":
                    self._connection.execute(
                        "INSERT INTO research_approval_expiry_policies "
                        "(approval_event_id, policy_type, expires_at_utc, recorded_at_utc) "
                        "VALUES (?, ?, ?, ?)",
                        (event_id, "expires_at" if expiry is not None else "no_expiry", expiry, occurred),
                    )
                self._connection.execute("COMMIT")
                return event_id
            except Exception:
                self._connection.execute("ROLLBACK")
                raise

    def get_approval_expiry_policy(self, approval_event_id: str) -> dict:
        """Return the persisted expiry rule; legacy approvals remain explicitly unbounded."""
        with self._lock:
            row = self._connection.execute(
                "SELECT p.* FROM research_approval_expiry_policies p "
                "JOIN research_hypothesis_events e ON e.event_id = p.approval_event_id "
                "WHERE p.approval_event_id = ? AND e.status = 'approved_for_validation'",
                (approval_event_id,),
            ).fetchone()
            if row is not None:
                return {**dict(row), "legacy": False}
            event = self._connection.execute(
                "SELECT status, occurred_at_utc FROM research_hypothesis_events WHERE event_id = ?",
                (approval_event_id,),
            ).fetchone()
            if event is None or event["status"] != "approved_for_validation":
                raise ApprovalAuthorizationError("approval event does not exist")
            return {
                "approval_event_id": approval_event_id,
                "policy_type": "no_expiry",
                "expires_at_utc": None,
                "recorded_at_utc": event["occurred_at_utc"],
                "legacy": True,
            }

    def assert_current_approval(self, hypothesis_id: str, approval_event_id: str,
                                *, now_utc: datetime) -> dict:
        """Reject revoked, superseded, or expired approvals using persisted policy."""
        now = _utc(now_utc)
        with self._lock:
            current = self._connection.execute(
                "SELECT event_id, status FROM research_hypothesis_events "
                "WHERE hypothesis_id = ? ORDER BY rowid DESC LIMIT 1",
                (hypothesis_id,),
            ).fetchone()
            if (current is None or current["status"] != "approved_for_validation"
                    or current["event_id"] != approval_event_id):
                raise ApprovalAuthorizationError("approval is no longer current")
            policy = self.get_approval_expiry_policy(approval_event_id)
            expiry = policy["expires_at_utc"]
            if expiry is not None and datetime.fromisoformat(now.replace("Z", "+00:00")) >= datetime.fromisoformat(expiry.replace("Z", "+00:00")):
                raise ApprovalAuthorizationError("approval has expired")
            return policy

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

    def accept_result(
        self,
        hypothesis_id: str,
        approval_event_id: str,
        result: Any,
        *,
        accepted_at_utc: datetime | None = None,
    ) -> dict:
        """Atomically accept one immutable result while its exact approval is current.

        The acceptance row is the canonical commit point. A later revocation does
        not erase a result accepted before it, while a revocation that commits
        first prevents acceptance. Replays for the same approval are idempotent
        only when the complete result is byte-for-byte canonical-equivalent.
        """
        if not isinstance(hypothesis_id, str) or not hypothesis_id.strip():
            raise ValueError("hypothesis_id must be non-empty")
        if not isinstance(approval_event_id, str) or not approval_event_id.strip():
            raise ValueError("approval_event_id must be non-empty")
        if not isinstance(result, Mapping):
            raise ValueError("accepted research result must be a mapping")
        result_data = dict(result)
        result_hypothesis_id = result_data.get("hypothesis_id")
        if result_hypothesis_id is not None and result_hypothesis_id != hypothesis_id:
            raise ValueError("accepted result does not match the approved hypothesis identity")
        if (result_data.get("research_only") is not True
                or result_data.get("candidate_modified") is not False
                or result_data.get("experiment_created") is not False
                or result_data.get("promotion_eligible") is not False
                or result_data.get("deployment_authorized") is not False
                or result_data.get("production_model_changed") is not False):
            raise ValueError("accepted research result violates the research-only boundary")
        encoded = _canonical(result_data)
        fingerprint = _hash(result_data)
        accepted_override = _utc(accepted_at_utc) if accepted_at_utc is not None else None
        result_id = "accepted_" + _hash({
            "hypothesis_id": hypothesis_id,
            "approval_event_id": approval_event_id,
            "result_fingerprint": fingerprint,
        })[:24]
        with self._lock:
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                existing = self._connection.execute(
                    "SELECT * FROM research_hypothesis_results "
                    "WHERE hypothesis_id = ? AND approval_event_id = ?",
                    (hypothesis_id, approval_event_id),
                ).fetchone()
                if existing is not None:
                    if (existing["result_fingerprint"] != fingerprint
                            or existing["result_json"] != encoded):
                        raise ValueError("approval already has a different accepted result")
                    self._connection.execute("COMMIT")
                    return {
                        **dict(existing),
                        "result": json.loads(existing["result_json"]),
                    }

                # Capture the default acceptance time only after BEGIN IMMEDIATE
                # has acquired SQLite's write reservation. Waiting for another
                # writer must not let a pre-expiry timestamp slip past expiry.
                accepted = accepted_override or _utc(None)
                current = self._connection.execute(
                    "SELECT event_id, status, actor, occurred_at_utc FROM research_hypothesis_events "
                    "WHERE hypothesis_id = ? ORDER BY rowid DESC LIMIT 1",
                    (hypothesis_id,),
                ).fetchone()
                if (current is None
                        or current["status"] != "approved_for_validation"
                        or current["event_id"] != approval_event_id
                        or not current["actor"].strip()
                        or current["actor"].strip().casefold() == "system"):
                    raise ApprovalAuthorizationError(
                        "approval is no longer current; result cannot be accepted"
                    )
                if _parse_utc(accepted) < _parse_utc(current["occurred_at_utc"]):
                    raise ValueError("result acceptance timestamp cannot precede its approval")

                # Check expiry under the same BEGIN IMMEDIATE transaction as
                # result insertion; concurrent writers serialize behind it.
                # Legacy approvals without a policy row retain no-expiry rules.
                expiry_policy = self._connection.execute(
                    "SELECT policy_type, expires_at_utc "
                    "FROM research_approval_expiry_policies WHERE approval_event_id = ?",
                    (approval_event_id,),
                ).fetchone()
                if (expiry_policy is not None
                        and expiry_policy["policy_type"] == "expires_at"
                        and _parse_utc(accepted) >= _parse_utc(expiry_policy["expires_at_utc"])):
                    raise ApprovalAuthorizationError(
                        "approval expired before result acceptance; result rejected"
                    )
                self._connection.execute(
                    "INSERT INTO research_hypothesis_results "
                    "(result_id, hypothesis_id, approval_event_id, result_fingerprint, result_json, accepted_at_utc) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (result_id, hypothesis_id, approval_event_id, fingerprint, encoded, accepted),
                )
                self._connection.execute("COMMIT")
                return {
                    "result_id": result_id,
                    "hypothesis_id": hypothesis_id,
                    "approval_event_id": approval_event_id,
                    "result_fingerprint": fingerprint,
                    "result_json": encoded,
                    "accepted_at_utc": accepted,
                    "result": json.loads(encoded),
                }
            except Exception:
                self._connection.execute("ROLLBACK")
                raise

    def get_accepted_result(self, hypothesis_id: str, approval_event_id: str) -> dict | None:
        """Return the durable canonical result accepted for an exact approval."""
        with self._lock:
            row = self._connection.execute(
                "SELECT * FROM research_hypothesis_results "
                "WHERE hypothesis_id = ? AND approval_event_id = ?",
                (hypothesis_id, approval_event_id),
            ).fetchone()
        if row is None:
            return None
        return {**dict(row), "result": json.loads(row["result_json"])}

    def get_accepted_result(self, hypothesis_id: str, approval_event_id: str) -> dict | None:
        """Return the durable canonical result accepted for an exact approval."""
        with self._lock:
            row = self._connection.execute(
                "SELECT * FROM research_hypothesis_results "
                "WHERE hypothesis_id = ? AND approval_event_id = ?",
                (hypothesis_id, approval_event_id),
            ).fetchone()
        if row is None:
            return None
        return {**dict(row), "result": json.loads(row["result_json"])}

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
