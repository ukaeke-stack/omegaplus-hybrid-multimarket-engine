"""Append-only, review-gated persistence for sport-scoped entity mappings.

This store records mapping proposals and review decisions. It never silently
resolves collisions and never mutates an earlier decision.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import hashlib
import re
import sqlite3

from omegaplus_engine.sports.identity import EntityMapping

_SHA256 = re.compile(r"^[0-9a-f]{64}$")


def _utc_timestamp(value: str, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a timezone-aware ISO-8601 timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field} must be a timezone-aware ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must be a timezone-aware ISO-8601 timestamp")
    return parsed.isoformat()


@dataclass(frozen=True, slots=True)
class MappingRecord:
    mapping_key: str
    status: str
    evidence_url: str
    evidence_sha256: str
    observed_at: str
    reviewer_id: str | None = None
    reviewed_at: str | None = None
    rationale: str | None = None


class SportIdentityMappingStore:
    """SQLite append-only proposal and decision ledger."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self.connection = connection
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA foreign_keys = ON")
        self.connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS identity_mapping_proposals (
                mapping_key TEXT PRIMARY KEY,
                provider_id TEXT NOT NULL,
                sport_id TEXT NOT NULL,
                entity_type TEXT NOT NULL,
                provider_namespace TEXT NOT NULL,
                external_id TEXT NOT NULL,
                canonical_id TEXT NOT NULL,
                mapping_version TEXT NOT NULL,
                evidence_url TEXT NOT NULL,
                evidence_sha256 TEXT NOT NULL,
                observed_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS identity_mapping_reviews (
                review_id INTEGER PRIMARY KEY AUTOINCREMENT,
                mapping_key TEXT NOT NULL REFERENCES identity_mapping_proposals(mapping_key),
                decision TEXT NOT NULL CHECK (decision IN ('approved', 'rejected')),
                reviewer_id TEXT NOT NULL,
                reviewed_at TEXT NOT NULL,
                rationale TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_identity_mapping_reviews_key
                ON identity_mapping_reviews(mapping_key, review_id);
            CREATE TRIGGER IF NOT EXISTS identity_mapping_proposals_no_update
            BEFORE UPDATE ON identity_mapping_proposals
            BEGIN SELECT RAISE(ABORT, 'mapping proposals are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS identity_mapping_proposals_no_delete
            BEFORE DELETE ON identity_mapping_proposals
            BEGIN SELECT RAISE(ABORT, 'mapping proposals are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS identity_mapping_reviews_no_update
            BEFORE UPDATE ON identity_mapping_reviews
            BEGIN SELECT RAISE(ABORT, 'mapping reviews are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS identity_mapping_reviews_no_delete
            BEFORE DELETE ON identity_mapping_reviews
            BEGIN SELECT RAISE(ABORT, 'mapping reviews are append-only'); END;
            """
        )

    def propose(
        self,
        mapping: EntityMapping,
        *,
        evidence_url: str,
        evidence_sha256: str,
        observed_at: str,
    ) -> MappingRecord:
        if not isinstance(mapping, EntityMapping):
            raise TypeError("mapping must be an EntityMapping")
        if not isinstance(evidence_url, str) or not evidence_url.startswith(("https://", "http://")):
            raise ValueError("evidence_url must be an absolute HTTP(S) URL")
        if not isinstance(evidence_sha256, str) or not _SHA256.fullmatch(evidence_sha256):
            raise ValueError("evidence_sha256 must be a lowercase SHA-256 digest")
        timestamp = _utc_timestamp(observed_at, "observed_at")
        ref = mapping.provider_reference
        identity = mapping.canonical_identity
        values = (
            mapping.key, ref.provider_id, ref.sport_id, ref.entity_type,
            ref.provider_namespace, ref.external_id, identity.canonical_id,
            mapping.mapping_version, evidence_url, evidence_sha256, timestamp,
        )
        with self.connection:
            existing = self.connection.execute(
                "SELECT * FROM identity_mapping_proposals WHERE mapping_key = ?",
                (mapping.key,),
            ).fetchone()
            if existing is None:
                self.connection.execute(
                    """INSERT INTO identity_mapping_proposals (
                        mapping_key, provider_id, sport_id, entity_type,
                        provider_namespace, external_id, canonical_id,
                        mapping_version, evidence_url, evidence_sha256, observed_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    values,
                )
            elif tuple(existing) != values:
                raise ValueError("mapping key already exists with different proposal evidence")
        return self.get(mapping.key)

    def review(
        self,
        mapping_key: str,
        *,
        decision: str,
        reviewer_id: str,
        reviewed_at: str,
        rationale: str,
    ) -> MappingRecord:
        if decision not in {"approved", "rejected"}:
            raise ValueError("decision must be approved or rejected")
        if not isinstance(reviewer_id, str) or not reviewer_id.strip():
            raise ValueError("reviewer_id is required")
        if not isinstance(rationale, str) or not rationale.strip():
            raise ValueError("rationale is required")
        timestamp = _utc_timestamp(reviewed_at, "reviewed_at")
        with self.connection:
            proposal = self.connection.execute(
                "SELECT * FROM identity_mapping_proposals WHERE mapping_key = ?",
                (mapping_key,),
            ).fetchone()
            if proposal is None:
                raise KeyError(f"Unknown mapping proposal: {mapping_key}")
            latest = self.connection.execute(
                """SELECT decision, reviewer_id, reviewed_at, rationale
                   FROM identity_mapping_reviews WHERE mapping_key = ?
                   ORDER BY review_id DESC LIMIT 1""",
                (mapping_key,),
            ).fetchone()
            if latest is not None:
                raise ValueError("mapping proposal already has a terminal review")
            if decision == "approved":
                collision = self.connection.execute(
                    """SELECT p.mapping_key
                       FROM identity_mapping_proposals p
                       JOIN identity_mapping_reviews r ON r.mapping_key = p.mapping_key
                       WHERE p.provider_id = ? AND p.sport_id = ?
                         AND p.entity_type = ? AND p.provider_namespace = ?
                         AND p.external_id = ? AND r.decision = 'approved'
                       LIMIT 1""",
                    tuple(proposal[k] for k in (
                        "provider_id", "sport_id", "entity_type",
                        "provider_namespace", "external_id",
                    )),
                ).fetchone()
                if collision is not None:
                    raise ValueError("provider reference already has an approved mapping")
            self.connection.execute(
                """INSERT INTO identity_mapping_reviews
                   (mapping_key, decision, reviewer_id, reviewed_at, rationale)
                   VALUES (?, ?, ?, ?, ?)""",
                (mapping_key, decision, reviewer_id.strip(), timestamp, rationale.strip()),
            )
        return self.get(mapping_key)

    def get(self, mapping_key: str) -> MappingRecord:
        proposal = self.connection.execute(
            "SELECT * FROM identity_mapping_proposals WHERE mapping_key = ?",
            (mapping_key,),
        ).fetchone()
        if proposal is None:
            raise KeyError(f"Unknown mapping proposal: {mapping_key}")
        review = self.connection.execute(
            """SELECT decision, reviewer_id, reviewed_at, rationale
               FROM identity_mapping_reviews WHERE mapping_key = ?
               ORDER BY review_id DESC LIMIT 1""",
            (mapping_key,),
        ).fetchone()
        return MappingRecord(
            mapping_key=mapping_key,
            status=review["decision"] if review else "pending",
            evidence_url=proposal["evidence_url"],
            evidence_sha256=proposal["evidence_sha256"],
            observed_at=proposal["observed_at"],
            reviewer_id=review["reviewer_id"] if review else None,
            reviewed_at=review["reviewed_at"] if review else None,
            rationale=review["rationale"] if review else None,
        )

    def approved_mapping_count(self) -> int:
        row = self.connection.execute(
            "SELECT COUNT(*) FROM identity_mapping_reviews WHERE decision = 'approved'"
        ).fetchone()
        return int(row[0])
