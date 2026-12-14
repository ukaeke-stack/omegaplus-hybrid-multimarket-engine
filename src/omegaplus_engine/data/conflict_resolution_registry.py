"""SQLite append-only persistence for fixture conflict decisions."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import threading

from omegaplus_engine.data.conflict_resolution import FixtureIdentity, ResolutionDecision


def _utc(value: datetime) -> str:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("decision timestamp must be timezone-aware")
    if value.utcoffset().total_seconds() != 0:
        raise ValueError("decision timestamp must be expressed in UTC")
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _fingerprint(payload: dict) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _fixture_payload(fixture: FixtureIdentity) -> dict:
    return {
        "kickoff_utc": _utc(fixture.kickoff_utc),
        "competition": fixture.competition,
        "home_team": fixture.home_team,
        "away_team": fixture.away_team,
    }


class ConflictDecisionRegistry:
    """Persist decision history atomically; never update or delete a decision.

    reviewer_subject is audit metadata only. Authentication and authorization
    must be performed by a trusted service before this registry is called.
    """

    def __init__(self, database: str | Path = ":memory:") -> None:
        self._connection = sqlite3.connect(
            str(database), check_same_thread=False, isolation_level=None
        )
        self._connection.row_factory = sqlite3.Row
        self._connection.execute("PRAGMA foreign_keys = ON")
        self._lock = threading.RLock()
        self._initialize()

    def _initialize(self) -> None:
        self._connection.executescript("""
            CREATE TABLE IF NOT EXISTS fixture_conflict_decisions (
                decision_id TEXT PRIMARY KEY,
                fixture_fingerprint TEXT NOT NULL,
                kickoff_utc TEXT NOT NULL,
                competition TEXT NOT NULL,
                home_team TEXT NOT NULL,
                away_team TEXT NOT NULL,
                selected_match_id TEXT NOT NULL,
                reviewer_subject TEXT NOT NULL,
                decided_at_utc TEXT NOT NULL,
                rationale TEXT NOT NULL,
                supersedes_decision_id TEXT REFERENCES fixture_conflict_decisions(decision_id),
                decision_fingerprint TEXT NOT NULL UNIQUE
            );
            CREATE INDEX IF NOT EXISTS idx_fixture_conflict_decisions_history
                ON fixture_conflict_decisions(fixture_fingerprint, decided_at_utc, decision_id);
            CREATE TRIGGER IF NOT EXISTS fixture_conflict_decisions_no_update
                BEFORE UPDATE ON fixture_conflict_decisions
                BEGIN SELECT RAISE(ABORT, 'fixture conflict decisions are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS fixture_conflict_decisions_no_delete
                BEFORE DELETE ON fixture_conflict_decisions
                BEGIN SELECT RAISE(ABORT, 'fixture conflict decisions are append-only'); END;
        """)

    def close(self) -> None:
        with self._lock:
            self._connection.close()

    def record(self, decision: ResolutionDecision) -> bool:
        """Insert a decision; exact retries are idempotent, altered retries fail."""
        if not isinstance(decision, ResolutionDecision):
            raise ValueError("decision must be a ResolutionDecision")
        fixture = _fixture_payload(decision.fixture)
        occurred = _utc(decision.decided_at_utc)
        fixture_hash = _fingerprint(fixture)
        payload = {
            "decision_id": decision.decision_id,
            "fixture": fixture,
            "selected_match_id": decision.selected_match_id,
            "reviewer_subject": decision.reviewer_subject,
            "decided_at_utc": occurred,
            "rationale": decision.rationale,
            "supersedes_decision_id": decision.supersedes_decision_id,
        }
        decision_hash = _fingerprint(payload)

        with self._lock:
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                existing = self._connection.execute(
                    "SELECT decision_fingerprint FROM fixture_conflict_decisions WHERE decision_id = ?",
                    (decision.decision_id,),
                ).fetchone()
                if existing is not None:
                    if existing["decision_fingerprint"] != decision_hash:
                        raise ValueError("decision_id already exists with different decision content")
                    self._connection.execute("COMMIT")
                    return False

                current = self._connection.execute(
                    "SELECT decision_id, decided_at_utc FROM fixture_conflict_decisions "
                    "WHERE fixture_fingerprint = ? AND decision_id NOT IN "
                    "(SELECT supersedes_decision_id FROM fixture_conflict_decisions "
                    "WHERE supersedes_decision_id IS NOT NULL) "
                    "ORDER BY decided_at_utc DESC, decision_id DESC",
                    (fixture_hash,),
                ).fetchall()
                prior_id = decision.supersedes_decision_id
                if not current and prior_id is not None:
                    raise ValueError("cannot supersede a decision when no current decision exists")
                if current and prior_id != current[0]["decision_id"]:
                    raise ValueError("new decision must explicitly supersede the current decision")
                if len(current) > 1:
                    raise ValueError("fixture decision history is ambiguous")
                if prior_id is not None:
                    prior = self._connection.execute(
                        "SELECT fixture_fingerprint, decided_at_utc FROM fixture_conflict_decisions "
                        "WHERE decision_id = ?", (prior_id,),
                    ).fetchone()
                    if prior is None or prior["fixture_fingerprint"] != fixture_hash:
                        raise ValueError("superseded decision must belong to the same fixture")
                    if datetime.fromisoformat(occurred.replace("Z", "+00:00")) <= datetime.fromisoformat(
                        prior["decided_at_utc"].replace("Z", "+00:00")
                    ):
                        raise ValueError("superseding decision must have a later timestamp")
                self._connection.execute(
                    "INSERT INTO fixture_conflict_decisions VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (decision.decision_id, fixture_hash, fixture["kickoff_utc"],
                     fixture["competition"], fixture["home_team"], fixture["away_team"],
                     decision.selected_match_id, decision.reviewer_subject, occurred,
                     decision.rationale, prior_id, decision_hash),
                )
                self._connection.execute("COMMIT")
                return True
            except Exception:
                self._connection.execute("ROLLBACK")
                raise

    def list_for_fixture(self, fixture: FixtureIdentity) -> tuple[ResolutionDecision, ...]:
        """Return complete immutable history for one normalized fixture."""
        fixture_hash = _fingerprint(_fixture_payload(fixture))
        with self._lock:
            rows = self._connection.execute(
                "SELECT * FROM fixture_conflict_decisions WHERE fixture_fingerprint = ? "
                "ORDER BY decided_at_utc, decision_id", (fixture_hash,),
            ).fetchall()
        return tuple(
            ResolutionDecision(
                decision_id=row["decision_id"],
                fixture=FixtureIdentity(
                    datetime.fromisoformat(row["kickoff_utc"].replace("Z", "+00:00")),
                    row["competition"], row["home_team"], row["away_team"],
                ),
                selected_match_id=row["selected_match_id"],
                reviewer_subject=row["reviewer_subject"],
                decided_at_utc=datetime.fromisoformat(row["decided_at_utc"].replace("Z", "+00:00")),
                rationale=row["rationale"],
                supersedes_decision_id=row["supersedes_decision_id"],
            )
            for row in rows
        )

    def reconcile(self, records):
        """Reconcile records using the complete persisted decision history."""
        from omegaplus_engine.data.conflict_resolution import (
            FixtureIdentity,
            reconcile_conflicts,
        )

        rows = list(records)
        fixtures = {
            FixtureIdentity.from_record(row)
            for row in rows
        }
        decisions = tuple(
            decision
            for fixture in sorted(
                fixtures,
                key=lambda item: (
                    item.kickoff_utc, item.competition,
                    item.home_team, item.away_team,
                ),
            )
            for decision in self.list_for_fixture(fixture)
        )
        return reconcile_conflicts(rows, decisions)
