"""Human-reviewed cross-provider match identity crosswalk.

Provider match IDs are source-scoped and are never treated as interchangeable.
A proposed link remains pending until an explicit, evidence-referenced decision
maps both source identities to one canonical match ID.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
import threading


def _utc(value: datetime, field: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc)


def _stamp(value: datetime) -> str:
    return _utc(value, "timestamp").isoformat(timespec="microseconds").replace("+00:00", "Z")


def _required(value: str, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty string")
    return value.strip()


@dataclass(frozen=True, slots=True)
class IdentityCandidate:
    candidate_id: int
    left_source_id: str
    left_external_match_id: str
    right_source_id: str
    right_external_match_id: str
    rationale: str
    evidence_reference: str
    proposed_at_utc: datetime
    idempotency_key: str


@dataclass(frozen=True, slots=True)
class IdentityDecision:
    decision_id: int
    candidate_id: int
    status: str
    canonical_match_id: str | None
    reviewer: str
    evidence_reference: str
    decided_at_utc: datetime


class MatchIdentityCrosswalk:
    """Store review proposals and append-only decisions for cross-source IDs.

    This class does not fuzzy-match fixtures, merge provider IDs, or designate
    a source as authoritative. Callers must supply a reason and evidence
    reference for each proposal; approval additionally requires a reviewer,
    decision evidence and a stable canonical match ID.
    """

    def __init__(self, database: str | Path, *, timeout_seconds: float = 10.0) -> None:
        self.database = str(database)
        if isinstance(timeout_seconds, bool) or not isinstance(timeout_seconds, (int, float)) or timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")
        if self.database != ":memory:":
            Path(self.database).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._db = sqlite3.connect(
            self.database, timeout=float(timeout_seconds), isolation_level=None,
            check_same_thread=False,
        )
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys = ON")
        if self.database != ":memory:":
            self._db.execute("PRAGMA journal_mode = WAL")
            self._db.execute("PRAGMA synchronous = FULL")
        self._db.executescript("""
            CREATE TABLE IF NOT EXISTS identity_candidates (
                candidate_id INTEGER PRIMARY KEY AUTOINCREMENT,
                left_source_id TEXT NOT NULL,
                left_external_match_id TEXT NOT NULL,
                right_source_id TEXT NOT NULL,
                right_external_match_id TEXT NOT NULL,
                rationale TEXT NOT NULL,
                evidence_reference TEXT NOT NULL,
                proposed_at_utc TEXT NOT NULL,
                idempotency_key TEXT NOT NULL UNIQUE,
                CHECK (left_source_id <> right_source_id OR
                       left_external_match_id <> right_external_match_id)
            );
            CREATE TABLE IF NOT EXISTS identity_decisions (
                decision_id INTEGER PRIMARY KEY AUTOINCREMENT,
                candidate_id INTEGER NOT NULL REFERENCES identity_candidates(candidate_id),
                status TEXT NOT NULL CHECK (status IN ('approved', 'rejected')),
                canonical_match_id TEXT,
                reviewer TEXT NOT NULL,
                evidence_reference TEXT NOT NULL,
                decided_at_utc TEXT NOT NULL,
                CHECK ((status = 'approved' AND canonical_match_id IS NOT NULL) OR
                       (status = 'rejected' AND canonical_match_id IS NULL))
            );
            CREATE INDEX IF NOT EXISTS idx_identity_decisions_candidate
                ON identity_decisions(candidate_id, decision_id);
            CREATE TRIGGER IF NOT EXISTS identity_candidates_no_update
                BEFORE UPDATE ON identity_candidates
                BEGIN SELECT RAISE(ABORT, 'identity candidates are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS identity_candidates_no_delete
                BEFORE DELETE ON identity_candidates
                BEGIN SELECT RAISE(ABORT, 'identity candidates are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS identity_decisions_no_update
                BEFORE UPDATE ON identity_decisions
                BEGIN SELECT RAISE(ABORT, 'identity decisions are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS identity_decisions_no_delete
                BEFORE DELETE ON identity_decisions
                BEGIN SELECT RAISE(ABORT, 'identity decisions are append-only'); END;
        """)

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def __enter__(self) -> "MatchIdentityCrosswalk":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    @staticmethod
    def _candidate(row: sqlite3.Row) -> IdentityCandidate:
        return IdentityCandidate(
            candidate_id=row["candidate_id"],
            left_source_id=row["left_source_id"],
            left_external_match_id=row["left_external_match_id"],
            right_source_id=row["right_source_id"],
            right_external_match_id=row["right_external_match_id"],
            rationale=row["rationale"],
            evidence_reference=row["evidence_reference"],
            proposed_at_utc=datetime.fromisoformat(row["proposed_at_utc"].replace("Z", "+00:00")).astimezone(timezone.utc),
            idempotency_key=row["idempotency_key"],
        )

    @staticmethod
    def _decision(row: sqlite3.Row) -> IdentityDecision:
        return IdentityDecision(
            decision_id=row["decision_id"],
            candidate_id=row["candidate_id"],
            status=row["status"],
            canonical_match_id=row["canonical_match_id"],
            reviewer=row["reviewer"],
            evidence_reference=row["evidence_reference"],
            decided_at_utc=datetime.fromisoformat(row["decided_at_utc"].replace("Z", "+00:00")).astimezone(timezone.utc),
        )

    def propose_link(
        self, *, left_source_id: str, left_external_match_id: str,
        right_source_id: str, right_external_match_id: str,
        rationale: str, evidence_reference: str, proposed_at_utc: datetime,
        idempotency_key: str,
    ) -> IdentityCandidate:
        left_source = _required(left_source_id, "left_source_id")
        left_match = _required(left_external_match_id, "left_external_match_id")
        right_source = _required(right_source_id, "right_source_id")
        right_match = _required(right_external_match_id, "right_external_match_id")
        reason = _required(rationale, "rationale")
        evidence = _required(evidence_reference, "evidence_reference")
        key = _required(idempotency_key, "idempotency_key")
        proposed = _stamp(_utc(proposed_at_utc, "proposed_at_utc"))
        if (left_source, left_match) == (right_source, right_match):
            raise ValueError("a source identity cannot be linked to itself")
        # Canonicalize pair order so A-B and B-A cannot create duplicate proposals.
        left, right = sorted(((left_source, left_match), (right_source, right_match)))
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                self._db.execute(
                    """INSERT OR IGNORE INTO identity_candidates
                    (left_source_id, left_external_match_id, right_source_id,
                     right_external_match_id, rationale, evidence_reference,
                     proposed_at_utc, idempotency_key)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    (left[0], left[1], right[0], right[1], reason, evidence, proposed, key),
                )
                row = self._db.execute(
                    "SELECT * FROM identity_candidates WHERE idempotency_key = ?", (key,)
                ).fetchone()
                expected = (left[0], left[1], right[0], right[1], reason, evidence, proposed)
                actual = tuple(row[name] for name in (
                    "left_source_id", "left_external_match_id", "right_source_id",
                    "right_external_match_id", "rationale", "evidence_reference", "proposed_at_utc"
                ))
                if actual != expected:
                    raise ValueError("idempotency_key already refers to a different candidate")
                self._db.commit()
                return self._candidate(row)
            except Exception:
                self._db.rollback()
                raise

    def decide(
        self, candidate_id: int, *, status: str, reviewer: str,
        evidence_reference: str, decided_at_utc: datetime,
        canonical_match_id: str | None = None,
    ) -> IdentityDecision:
        if isinstance(candidate_id, bool) or not isinstance(candidate_id, int) or candidate_id < 1:
            raise ValueError("candidate_id must be a positive integer")
        if status not in {"approved", "rejected"}:
            raise ValueError("status must be 'approved' or 'rejected'")
        reviewer_value = _required(reviewer, "reviewer")
        evidence = _required(evidence_reference, "evidence_reference")
        decided = _stamp(_utc(decided_at_utc, "decided_at_utc"))
        canonical = _required(canonical_match_id, "canonical_match_id") if status == "approved" else None
        if status == "rejected" and canonical_match_id is not None:
            raise ValueError("rejected decisions cannot assign a canonical_match_id")
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                candidate = self._db.execute(
                    "SELECT * FROM identity_candidates WHERE candidate_id = ?", (candidate_id,)
                ).fetchone()
                if candidate is None:
                    raise KeyError(f"unknown identity candidate: {candidate_id}")
                if status == "approved":
                    identities = (
                        (candidate["left_source_id"], candidate["left_external_match_id"]),
                        (candidate["right_source_id"], candidate["right_external_match_id"]),
                    )
                    for source_id, external_id in identities:
                        rows = self._db.execute(
                            """SELECT d.canonical_match_id
                            FROM identity_candidates c
                            JOIN identity_decisions d ON d.candidate_id = c.candidate_id
                            WHERE d.status = 'approved'
                              AND d.decision_id = (SELECT MAX(d2.decision_id) FROM identity_decisions d2 WHERE d2.candidate_id = c.candidate_id)
                              AND ((c.left_source_id = ? AND c.left_external_match_id = ?)
                                OR (c.right_source_id = ? AND c.right_external_match_id = ?))
                            ORDER BY d.decision_id DESC""",
                            (source_id, external_id, source_id, external_id),
                        ).fetchall()
                        if any(row["canonical_match_id"] != canonical for row in rows):
                            raise ValueError(
                                f"source identity {source_id}:{external_id} is already approved "
                                "under a different canonical match ID"
                            )
                cursor = self._db.execute(
                    """INSERT INTO identity_decisions
                    (candidate_id, status, canonical_match_id, reviewer,
                     evidence_reference, decided_at_utc)
                    VALUES (?, ?, ?, ?, ?, ?)""",
                    (candidate_id, status, canonical, reviewer_value, evidence, decided),
                )
                row = self._db.execute(
                    "SELECT * FROM identity_decisions WHERE decision_id = ?",
                    (cursor.lastrowid,),
                ).fetchone()
                self._db.commit()
                return self._decision(row)
            except Exception:
                self._db.rollback()
                raise

    def candidate(self, candidate_id: int) -> IdentityCandidate | None:
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM identity_candidates WHERE candidate_id = ?", (candidate_id,)
            ).fetchone()
            return self._candidate(row) if row else None

    def decisions(self, candidate_id: int) -> tuple[IdentityDecision, ...]:
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM identity_decisions WHERE candidate_id = ? ORDER BY decision_id",
                (candidate_id,),
            ).fetchall()
            return tuple(self._decision(row) for row in rows)

    def canonical_id(self, source_id: str, external_match_id: str) -> str | None:
        source = _required(source_id, "source_id")
        external = _required(external_match_id, "external_match_id")
        with self._lock:
            rows = self._db.execute(
                """SELECT d.canonical_match_id
                FROM identity_candidates c
                JOIN identity_decisions d ON d.candidate_id = c.candidate_id
                WHERE d.status = 'approved'
                  AND d.decision_id = (SELECT MAX(d2.decision_id) FROM identity_decisions d2 WHERE d2.candidate_id = c.candidate_id)
                  AND ((c.left_source_id = ? AND c.left_external_match_id = ?)
                    OR (c.right_source_id = ? AND c.right_external_match_id = ?))
                ORDER BY d.decision_id""",
                (source, external, source, external),
            ).fetchall()
            values = {row["canonical_match_id"] for row in rows}
            if len(values) > 1:
                raise RuntimeError("crosswalk contains conflicting approved canonical IDs")
            return next(iter(values)) if values else None
