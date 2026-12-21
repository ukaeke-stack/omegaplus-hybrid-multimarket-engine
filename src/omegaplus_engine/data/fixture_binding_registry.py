"""Append-only, human-reviewed provider-to-canonical fixture bindings.

No fuzzy matching is performed. A provider fixture can be used for prospective
polling only when its latest recorded review decision is explicitly approved.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import sqlite3
import uuid
from pathlib import Path


_DECISIONS = {"approved", "rejected", "revoked"}
_SCHEMA = """
CREATE TABLE IF NOT EXISTS fixture_binding_decisions (
    decision_id TEXT PRIMARY KEY,
    provider_id TEXT NOT NULL,
    provider_fixture_id TEXT NOT NULL,
    canonical_fixture_id TEXT NOT NULL,
    decision TEXT NOT NULL CHECK(decision IN ('approved','rejected','revoked')),
    reviewer TEXT NOT NULL,
    provenance TEXT NOT NULL,
    rationale TEXT NOT NULL,
    decided_at_utc TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_fixture_binding_lookup
ON fixture_binding_decisions(provider_id, provider_fixture_id, decided_at_utc);
CREATE TRIGGER IF NOT EXISTS fixture_binding_no_update
BEFORE UPDATE ON fixture_binding_decisions BEGIN
    SELECT RAISE(ABORT, 'fixture binding decisions are append-only');
END;
CREATE TRIGGER IF NOT EXISTS fixture_binding_no_delete
BEFORE DELETE ON fixture_binding_decisions BEGIN
    SELECT RAISE(ABORT, 'fixture binding decisions are append-only');
END;
CREATE TABLE IF NOT EXISTS fixture_candidate_proposals (
    proposal_id TEXT PRIMARY KEY,
    provider_id TEXT NOT NULL,
    provider_fixture_id TEXT NOT NULL,
    kickoff_utc TEXT NOT NULL,
    competition TEXT NOT NULL,
    home_team TEXT NOT NULL,
    away_team TEXT NOT NULL,
    provider_status TEXT NOT NULL,
    source TEXT NOT NULL,
    evidence_fingerprint TEXT NOT NULL,
    observed_at_utc TEXT NOT NULL,
    created_at_utc TEXT NOT NULL,
    UNIQUE(provider_id, provider_fixture_id, evidence_fingerprint)
);
CREATE INDEX IF NOT EXISTS idx_fixture_candidate_review
ON fixture_candidate_proposals(provider_id, created_at_utc);
CREATE TRIGGER IF NOT EXISTS fixture_candidate_no_update
BEFORE UPDATE ON fixture_candidate_proposals BEGIN
    SELECT RAISE(ABORT, 'fixture candidate proposals are append-only');
END;
CREATE TRIGGER IF NOT EXISTS fixture_candidate_no_delete
BEFORE DELETE ON fixture_candidate_proposals BEGIN
    SELECT RAISE(ABORT, 'fixture candidate proposals are append-only');
END;
CREATE TABLE IF NOT EXISTS fixture_candidate_reviews (
    review_id TEXT PRIMARY KEY,
    proposal_id TEXT NOT NULL REFERENCES fixture_candidate_proposals(proposal_id),
    decision TEXT NOT NULL CHECK(decision IN ('dismissed','duplicate')),
    reviewer TEXT NOT NULL,
    rationale TEXT NOT NULL,
    reviewed_at_utc TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_fixture_candidate_reviews
ON fixture_candidate_reviews(proposal_id, reviewed_at_utc);
CREATE TRIGGER IF NOT EXISTS fixture_candidate_review_no_update
BEFORE UPDATE ON fixture_candidate_reviews BEGIN
    SELECT RAISE(ABORT, 'fixture candidate reviews are append-only');
END;
CREATE TRIGGER IF NOT EXISTS fixture_candidate_review_no_delete
BEFORE DELETE ON fixture_candidate_reviews BEGIN
    SELECT RAISE(ABORT, 'fixture candidate reviews are append-only');
END;
"""


def _utc(value: datetime) -> str:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("decided_at must be timezone-aware")
    return value.astimezone(timezone.utc).isoformat()


def _required(value: str, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} cannot be empty")
    return value.strip()


@dataclass(frozen=True, slots=True)
class ReviewedFixtureBinding:
    provider_id: str
    provider_fixture_id: str
    canonical_fixture_id: str
    reviewer: str
    provenance: str
    decision_id: str
    decided_at_utc: str


class FixtureBindingRegistry:
    """Durable review-decision log; lookup fails closed unless latest is approved."""

    def __init__(self, database: str | Path) -> None:
        if str(database) == ":memory:":
            raise ValueError("file-backed SQLite storage is required")
        self.database = str(database)
        with self._connect() as db:
            db.executescript(_SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.database, timeout=10, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA synchronous=FULL")
        return db

    def record_decision(
        self, *, provider_id: str, provider_fixture_id: str,
        canonical_fixture_id: str, decision: str, reviewer: str,
        provenance: str, rationale: str, decided_at: datetime,
        decision_id: str | None = None,
    ) -> str:
        provider_id = _required(provider_id, "provider_id")
        provider_fixture_id = _required(provider_fixture_id, "provider_fixture_id")
        canonical_fixture_id = _required(canonical_fixture_id, "canonical_fixture_id")
        reviewer = _required(reviewer, "reviewer")
        provenance = _required(provenance, "provenance")
        rationale = _required(rationale, "rationale")
        if decision not in _DECISIONS:
            raise ValueError("decision must be approved, rejected, or revoked")
        stamp = _utc(decided_at)
        identifier = _required(decision_id, "decision_id") if decision_id else str(uuid.uuid4())
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                """INSERT INTO fixture_binding_decisions
                (decision_id, provider_id, provider_fixture_id, canonical_fixture_id,
                 decision, reviewer, provenance, rationale, decided_at_utc)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (identifier, provider_id, provider_fixture_id, canonical_fixture_id,
                 decision, reviewer, provenance, rationale, stamp),
            )
            db.commit()
        return identifier

    def approved_binding(
        self, *, provider_id: str, provider_fixture_id: str,
    ) -> ReviewedFixtureBinding | None:
        provider_id = _required(provider_id, "provider_id")
        provider_fixture_id = _required(provider_fixture_id, "provider_fixture_id")
        with self._connect() as db:
            rows = db.execute(
                """SELECT * FROM fixture_binding_decisions
                WHERE provider_id=? AND provider_fixture_id=?
                ORDER BY rowid DESC""",
                (provider_id, provider_fixture_id),
            ).fetchall()
        if not rows or rows[0]["decision"] != "approved":
            return None
        # If storage was manually/importantly corrupted with multiple top decisions,
        # do not guess which canonical fixture is authoritative.
        newest = rows[0]
        same_latest_stamp = [r for r in rows if r["decided_at_utc"] == newest["decided_at_utc"]]
        if len({r["canonical_fixture_id"] for r in same_latest_stamp}) > 1:
            return None
        return ReviewedFixtureBinding(
            provider_id=newest["provider_id"],
            provider_fixture_id=newest["provider_fixture_id"],
            canonical_fixture_id=newest["canonical_fixture_id"],
            reviewer=newest["reviewer"],
            provenance=newest["provenance"],
            decision_id=newest["decision_id"],
            decided_at_utc=newest["decided_at_utc"],
        )

    def decisions(self, *, provider_id: str, provider_fixture_id: str) -> list[dict]:
        with self._connect() as db:
            rows = db.execute(
                """SELECT * FROM fixture_binding_decisions
                WHERE provider_id=? AND provider_fixture_id=? ORDER BY rowid""",
                (provider_id, provider_fixture_id),
            ).fetchall()
        return [dict(row) for row in rows]

    def approved_bindings(self, *, provider_id: str) -> tuple[ReviewedFixtureBinding, ...]:
        """List the latest explicitly approved bindings for one provider.

        This is a reviewed candidate queue, not an automatic fixture discovery
        feed. Provider IDs and fixture IDs are never inferred from team names.
        """
        provider_id = _required(provider_id, "provider_id")
        with self._connect() as db:
            keys = db.execute(
                """SELECT provider_fixture_id, MAX(rowid) AS latest_row
                FROM fixture_binding_decisions WHERE provider_id=?
                GROUP BY provider_fixture_id ORDER BY latest_row""",
                (provider_id,),
            ).fetchall()
            rows = []
            for key in keys:
                row = db.execute(
                    "SELECT * FROM fixture_binding_decisions WHERE rowid=?",
                    (key["latest_row"],),
                ).fetchone()
                if row is not None and row["decision"] == "approved":
                    rows.append(row)
        return tuple(
            ReviewedFixtureBinding(
                provider_id=row["provider_id"],
                provider_fixture_id=row["provider_fixture_id"],
                canonical_fixture_id=row["canonical_fixture_id"],
                reviewer=row["reviewer"],
                provenance=row["provenance"],
                decision_id=row["decision_id"],
                decided_at_utc=row["decided_at_utc"],
            )
            for row in rows
        )


@dataclass(frozen=True, slots=True)
class FixtureCandidateProposal:
    proposal_id: str
    provider_id: str
    provider_fixture_id: str
    kickoff_utc: str
    competition: str
    home_team: str
    away_team: str
    provider_status: str
    source: str
    evidence_fingerprint: str
    observed_at_utc: str
    review_status: str


def _required_timestamp(value: str, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty ISO-8601 timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field} must be an ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must include a timezone")
    return parsed.astimezone(timezone.utc).isoformat()


def _candidate_from_row(row: sqlite3.Row, review_status: str) -> FixtureCandidateProposal:
    return FixtureCandidateProposal(
        proposal_id=row["proposal_id"],
        provider_id=row["provider_id"],
        provider_fixture_id=row["provider_fixture_id"],
        kickoff_utc=row["kickoff_utc"],
        competition=row["competition"],
        home_team=row["home_team"],
        away_team=row["away_team"],
        provider_status=row["provider_status"],
        source=row["source"],
        evidence_fingerprint=row["evidence_fingerprint"],
        observed_at_utc=row["observed_at_utc"],
        review_status=review_status,
    )


def _registry_propose_candidate(
    self: FixtureBindingRegistry, *, provider_id: str, provider_fixture_id: str,
    kickoff_utc: str, competition: str, home_team: str, away_team: str,
    provider_status: str, source: str, evidence_fingerprint: str,
    observed_at_utc: str, proposal_id: str | None = None,
) -> str:
    provider_id = _required(provider_id, "provider_id")
    provider_fixture_id = _required(provider_fixture_id, "provider_fixture_id")
    competition = _required(competition, "competition")
    home_team = _required(home_team, "home_team")
    away_team = _required(away_team, "away_team")
    provider_status = _required(provider_status, "provider_status")
    source = _required(source, "source")
    evidence_fingerprint = _required(evidence_fingerprint, "evidence_fingerprint")
    kickoff_utc = _required_timestamp(kickoff_utc, "kickoff_utc")
    observed_at_utc = _required_timestamp(observed_at_utc, "observed_at_utc")
    identifier = _required(proposal_id, "proposal_id") if proposal_id else str(uuid.uuid4())
    with self._connect() as db:
        db.execute(
            """INSERT OR IGNORE INTO fixture_candidate_proposals
            (proposal_id,provider_id,provider_fixture_id,kickoff_utc,competition,
             home_team,away_team,provider_status,source,evidence_fingerprint,
             observed_at_utc,created_at_utc)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (identifier,provider_id,provider_fixture_id,kickoff_utc,competition,
             home_team,away_team,provider_status,source,evidence_fingerprint,
             observed_at_utc,datetime.now(timezone.utc).isoformat()),
        )
        row = db.execute(
            """SELECT proposal_id FROM fixture_candidate_proposals
            WHERE provider_id=? AND provider_fixture_id=? AND evidence_fingerprint=?""",
            (provider_id,provider_fixture_id,evidence_fingerprint),
        ).fetchone()
    return row["proposal_id"]


def _registry_pending_candidates(
    self: FixtureBindingRegistry, *, provider_id: str, limit: int = 500,
) -> tuple[FixtureCandidateProposal, ...]:
    provider_id = _required(provider_id, "provider_id")
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        raise ValueError("limit must be a positive integer")
    with self._connect() as db:
        rows = db.execute(
            """SELECT p.* FROM fixture_candidate_proposals p
            WHERE p.provider_id=? AND NOT EXISTS (
                SELECT 1 FROM fixture_candidate_reviews r WHERE r.proposal_id=p.proposal_id
            )
            ORDER BY p.created_at_utc,p.proposal_id LIMIT ?""",
            (provider_id,limit),
        ).fetchall()
    return tuple(_candidate_from_row(row,"pending_review") for row in rows)


def _registry_review_candidate(
    self: FixtureBindingRegistry, *, proposal_id: str, decision: str,
    reviewer: str, rationale: str, reviewed_at: datetime,
    review_id: str | None = None,
) -> str:
    proposal_id = _required(proposal_id,"proposal_id")
    reviewer = _required(reviewer,"reviewer")
    rationale = _required(rationale,"rationale")
    if decision not in {"dismissed","duplicate"}:
        raise ValueError("decision must be dismissed or duplicate")
    stamp = _utc(reviewed_at)
    identifier = _required(review_id,"review_id") if review_id else str(uuid.uuid4())
    with self._connect() as db:
        db.execute("BEGIN IMMEDIATE")
        exists = db.execute(
            "SELECT 1 FROM fixture_candidate_proposals WHERE proposal_id=?",
            (proposal_id,),
        ).fetchone()
        if exists is None:
            db.rollback()
            raise ValueError("unknown fixture candidate proposal")
        db.execute(
            """INSERT INTO fixture_candidate_reviews
            (review_id,proposal_id,decision,reviewer,rationale,reviewed_at_utc)
            VALUES (?,?,?,?,?,?)""",
            (identifier,proposal_id,decision,reviewer,rationale,stamp),
        )
        db.commit()
    return identifier


FixtureBindingRegistry.propose_candidate = _registry_propose_candidate
FixtureBindingRegistry.pending_candidates = _registry_pending_candidates
FixtureBindingRegistry.review_candidate = _registry_review_candidate
