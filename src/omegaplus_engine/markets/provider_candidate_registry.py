"""Durable provider candidate register with append-only review history.

Discovery records leads only. Explicit, attributable review events control the
current authorization state; candidate capability claims never auto-approve.
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from .provider_sources import ProviderSourceCandidate, RightsStatus


_STATES = {"approved", "rejected", "suspended", "revoked"}


class ProviderCandidateRegistry:
    def __init__(self, database_path: str | Path) -> None:
        self.path = str(database_path)
        if self.path == ":memory:":
            raise ValueError("durable file-backed SQLite storage is required")
        with closing(self._connect()) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS provider_candidates (
                    provider_id TEXT PRIMARY KEY,
                    candidate_json TEXT NOT NULL,
                    discovered_at_utc TEXT NOT NULL,
                    updated_at_utc TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS provider_review_events (
                    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    provider_id TEXT NOT NULL,
                    decision TEXT NOT NULL,
                    reviewer_id TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    evidence_references_json TEXT NOT NULL,
                    reviewed_at_utc TEXT NOT NULL,
                    FOREIGN KEY(provider_id) REFERENCES provider_candidates(provider_id)
                );
                CREATE INDEX IF NOT EXISTS idx_provider_review_history
                    ON provider_review_events(provider_id, event_id);
                CREATE TRIGGER IF NOT EXISTS provider_review_events_no_update
                BEFORE UPDATE ON provider_review_events
                BEGIN SELECT RAISE(ABORT, 'provider review history is append-only'); END;
                CREATE TRIGGER IF NOT EXISTS provider_review_events_no_delete
                BEFORE DELETE ON provider_review_events
                BEGIN SELECT RAISE(ABORT, 'provider review history is append-only'); END;
            """)

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA synchronous=FULL")
        return db

    @staticmethod
    def _utc(value: datetime) -> str:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("timestamp must be timezone-aware")
        return value.astimezone(timezone.utc).isoformat()

    @staticmethod
    def _candidate_payload(candidate: ProviderSourceCandidate) -> str:
        data = {
            field: getattr(candidate, field)
            for field in candidate.__dataclass_fields__
        }
        data["rights_status"] = candidate.rights_status.value
        if candidate.reviewed_at is not None:
            data["reviewed_at"] = candidate.reviewed_at.isoformat()
        return json.dumps(data, sort_keys=True, separators=(",", ":"))

    def record_discovery(self, candidate: ProviderSourceCandidate, *, discovered_at_utc: datetime) -> bool:
        if not isinstance(candidate, ProviderSourceCandidate):
            raise TypeError("candidate must be ProviderSourceCandidate")
        if candidate.rights_status is not RightsStatus.UNREVIEWED:
            raise ValueError("discovery intake accepts only unreviewed candidates")
        timestamp = self._utc(discovered_at_utc)
        payload = self._candidate_payload(candidate)
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT candidate_json FROM provider_candidates WHERE provider_id=?",
                (candidate.provider_id,),
            ).fetchone()
            if row is not None:
                existing = json.loads(row["candidate_json"])
                incoming = json.loads(payload)
                if existing != incoming:
                    raise ValueError("provider candidate identity already exists with different evidence")
                db.commit()
                return False
            db.execute(
                "INSERT INTO provider_candidates VALUES(?,?,?,?)",
                (candidate.provider_id, payload, timestamp, timestamp),
            )
            db.commit()
        return True

    def review(
        self, provider_id: str, *, decision: str, reviewer_id: str, reason: str,
        evidence_references: tuple[str, ...], reviewed_at_utc: datetime,
    ) -> int:
        if decision not in _STATES:
            raise ValueError("decision must be approved, rejected, suspended, or revoked")
        if not provider_id.strip() or not reviewer_id.strip() or not reason.strip():
            raise ValueError("provider, reviewer identity, and review reason are required")
        if not evidence_references or any(not ref.strip() for ref in evidence_references):
            raise ValueError("at least one non-empty evidence reference is required")
        timestamp = self._utc(reviewed_at_utc)
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM provider_candidates WHERE provider_id=?", (provider_id,)).fetchone() is None:
                raise KeyError("provider candidate has not been discovered")
            cursor = db.execute(
                """INSERT INTO provider_review_events
                   (provider_id,decision,reviewer_id,reason,evidence_references_json,reviewed_at_utc)
                   VALUES(?,?,?,?,?,?)""",
                (provider_id, decision, reviewer_id, reason,
                 json.dumps(evidence_references, separators=(",", ":")), timestamp),
            )
            db.commit()
            return int(cursor.lastrowid)

    def get_candidate(self, provider_id: str) -> dict | None:
        with closing(self._connect()) as db:
            candidate = db.execute(
                "SELECT * FROM provider_candidates WHERE provider_id=?", (provider_id,)
            ).fetchone()
            if candidate is None:
                return None
            event = db.execute(
                """SELECT * FROM provider_review_events WHERE provider_id=?
                   ORDER BY event_id DESC LIMIT 1""", (provider_id,)
            ).fetchone()
        data = json.loads(candidate["candidate_json"])
        data["current_decision"] = event["decision"] if event else "unreviewed"
        data["reviewer_id"] = event["reviewer_id"] if event else None
        data["reviewed_at_utc"] = event["reviewed_at_utc"] if event else None
        is_approved = event is not None and event["decision"] == "approved"
        candidate_data = {
            key: data[key] for key in ProviderSourceCandidate.__dataclass_fields__
        }
        candidate_data["rights_status"] = RightsStatus.APPROVED if is_approved else RightsStatus.UNREVIEWED
        candidate_data["approved_by"] = event["reviewer_id"] if is_approved else None
        candidate_data["reviewed_at"] = (
            datetime.fromisoformat(event["reviewed_at_utc"]) if is_approved else None
        )
        data["assessment"] = ProviderSourceCandidate(**candidate_data).assessment()
        return data

    def review_history(self, provider_id: str) -> tuple[dict, ...]:
        with closing(self._connect()) as db:
            rows = db.execute(
                "SELECT * FROM provider_review_events WHERE provider_id=? ORDER BY event_id",
                (provider_id,),
            ).fetchall()
        return tuple({
            "event_id": row["event_id"], "decision": row["decision"],
            "reviewer_id": row["reviewer_id"], "reason": row["reason"],
            "evidence_references": tuple(json.loads(row["evidence_references_json"])),
            "reviewed_at_utc": row["reviewed_at_utc"],
        } for row in rows)

    def eligible_providers(self, *, purpose: str) -> tuple[str, ...]:
        if purpose not in {"live_capture", "historical_benchmark"}:
            raise ValueError("unknown provider eligibility purpose")
        with closing(self._connect()) as db:
            rows = db.execute("""
                SELECT c.provider_id, c.candidate_json,
                       (SELECT e.decision FROM provider_review_events e
                        WHERE e.provider_id=c.provider_id ORDER BY e.event_id DESC LIMIT 1) AS decision
                FROM provider_candidates c
            """).fetchall()
        eligible = []
        for row in rows:
            if row["decision"] != "approved":
                continue
            candidate = json.loads(row["candidate_json"])
            assessment = ProviderSourceCandidate(**{
                **candidate, "rights_status": RightsStatus.APPROVED,
                "approved_by": "registry-review", "reviewed_at": datetime.now(timezone.utc)
            }).assessment()
            allowed = assessment.eligible_for_live_capture if purpose == "live_capture" else assessment.eligible_for_historical_benchmark
            if allowed:
                eligible.append(row["provider_id"])
        return tuple(sorted(eligible))
