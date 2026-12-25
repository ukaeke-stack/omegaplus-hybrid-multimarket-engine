"""Append-only proposal queue for discovered provider fixtures.

A proposal is not a canonical binding and cannot authorize result polling.
Human review must separately create a FixtureBindingRegistry decision.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
import uuid


_SCHEMA = """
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
    decision TEXT NOT NULL CHECK(decision IN ('verified','dismissed','duplicate')),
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


def _required(value: str, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be non-empty")
    return value.strip()


def _timestamp(value: str, field: str) -> str:
    value = _required(value, field)
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field} must be ISO-8601") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must include a timezone")
    return parsed.astimezone(timezone.utc).isoformat()


@dataclass(frozen=True, slots=True)
class FixtureCandidate:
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


class FixtureCandidateRegistry:
    """Persist discovered fixtures for review without approving identity."""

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
        db.execute("PRAGMA foreign_keys=ON")
        return db

    def propose(
        self, *, provider_id: str, provider_fixture_id: str, kickoff_utc: str,
        competition: str, home_team: str, away_team: str, provider_status: str,
        source: str, evidence_fingerprint: str, observed_at_utc: str,
        proposal_id: str | None = None,
    ) -> str:
        fields = {
            "provider_id": provider_id, "provider_fixture_id": provider_fixture_id,
            "competition": competition, "home_team": home_team, "away_team": away_team,
            "provider_status": provider_status, "source": source,
            "evidence_fingerprint": evidence_fingerprint,
        }
        fields = {key: _required(value, key) for key, value in fields.items()}
        kickoff = _timestamp(kickoff_utc, "kickoff_utc")
        observed = _timestamp(observed_at_utc, "observed_at_utc")
        identifier = _required(proposal_id, "proposal_id") if proposal_id else str(uuid.uuid4())
        with self._connect() as db:
            db.execute(
                """INSERT OR IGNORE INTO fixture_candidate_proposals
                (proposal_id,provider_id,provider_fixture_id,kickoff_utc,competition,
                 home_team,away_team,provider_status,source,evidence_fingerprint,
                 observed_at_utc,created_at_utc) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                (identifier,fields["provider_id"],fields["provider_fixture_id"],kickoff,
                 fields["competition"],fields["home_team"],fields["away_team"],
                 fields["provider_status"],fields["source"],fields["evidence_fingerprint"],
                 observed,datetime.now(timezone.utc).isoformat()),
            )
            row = db.execute(
                """SELECT proposal_id FROM fixture_candidate_proposals
                WHERE provider_id=? AND provider_fixture_id=? AND evidence_fingerprint=?""",
                (fields["provider_id"],fields["provider_fixture_id"],fields["evidence_fingerprint"]),
            ).fetchone()
        return row["proposal_id"]

    def pending(self, *, provider_id: str, limit: int = 500) -> tuple[FixtureCandidate, ...]:
        provider_id = _required(provider_id, "provider_id")
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
            raise ValueError("limit must be a positive integer")
        with self._connect() as db:
            rows = db.execute(
                """SELECT p.* FROM fixture_candidate_proposals p
                WHERE p.provider_id=? AND NOT EXISTS (
                    SELECT 1 FROM fixture_candidate_reviews r WHERE r.proposal_id=p.proposal_id
                ) ORDER BY p.created_at_utc,p.proposal_id LIMIT ?""",
                (provider_id,limit),
            ).fetchall()
        return tuple(
            FixtureCandidate(
                **{key: row[key] for key in FixtureCandidate.__dataclass_fields__}
            )
            for row in rows
        )

    def review(
        self, *, proposal_id: str, decision: str, reviewer: str,
        rationale: str, reviewed_at: datetime, review_id: str | None = None,
    ) -> str:
        proposal_id = _required(proposal_id, "proposal_id")
        reviewer = _required(reviewer, "reviewer")
        rationale = _required(rationale, "rationale")
        if decision not in {"verified", "dismissed", "duplicate"}:
            raise ValueError("decision must be verified, dismissed or duplicate")
        if (
            not isinstance(reviewed_at, datetime)
            or reviewed_at.tzinfo is None
            or reviewed_at.utcoffset() is None
        ):
            raise ValueError("reviewed_at must be timezone-aware")
        stamp = reviewed_at.astimezone(timezone.utc).isoformat()
        identifier = _required(review_id, "review_id") if review_id else str(uuid.uuid4())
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
