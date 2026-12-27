"""Append-only SQLite persistence for reviewed sport-scoped entity mappings.

A provider reference can have at most one active verified canonical target.
Conflicting candidates are retained as quarantined review records rather than
silently overwriting a previous mapping.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import threading

from omegaplus_engine.sports.identity import (
    CanonicalEntityIdentity, EntityMapping, ProviderEntityReference,
)


def _utc(value: datetime, field: str) -> str:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _digest(payload: dict[str, object]) -> str:
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class EntityMappingStore:
    """Persistent, append-only mapping decisions with collision quarantine."""

    def __init__(self, database: str | Path = ":memory:") -> None:
        self._db = sqlite3.connect(str(database), check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys=ON")
        if str(database) != ":memory:":
            self._db.execute("PRAGMA journal_mode=WAL")
        self._lock = threading.RLock()
        self._db.executescript("""
            CREATE TABLE IF NOT EXISTS entity_mapping_decisions (
                decision_id INTEGER PRIMARY KEY AUTOINCREMENT,
                provider_key TEXT NOT NULL,
                canonical_key TEXT NOT NULL,
                provider_id TEXT NOT NULL,
                sport_id TEXT NOT NULL,
                entity_type TEXT NOT NULL,
                provider_namespace TEXT NOT NULL,
                external_id TEXT NOT NULL,
                canonical_id TEXT NOT NULL,
                mapping_version TEXT NOT NULL,
                status TEXT NOT NULL CHECK(status IN ('verified','quarantined','rejected')),
                evidence_reference TEXT,
                reviewer_id TEXT,
                reviewed_at_utc TEXT,
                decision_fingerprint TEXT NOT NULL UNIQUE,
                inserted_at_utc TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
            );
            CREATE INDEX IF NOT EXISTS idx_entity_mapping_provider
                ON entity_mapping_decisions(provider_key, decision_id);
            CREATE INDEX IF NOT EXISTS idx_entity_mapping_canonical
                ON entity_mapping_decisions(canonical_key, decision_id);
            CREATE TRIGGER IF NOT EXISTS entity_mapping_no_update
                BEFORE UPDATE ON entity_mapping_decisions
                BEGIN SELECT RAISE(ABORT, 'entity mapping decisions are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS entity_mapping_no_delete
                BEFORE DELETE ON entity_mapping_decisions
                BEGIN SELECT RAISE(ABORT, 'entity mapping decisions are append-only'); END;
        """)

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def record(
        self, mapping: EntityMapping, *, status: str = "quarantined",
        evidence_reference: str | None = None, reviewer_id: str | None = None,
        reviewed_at_utc: datetime | None = None,
    ) -> dict[str, object]:
        if not isinstance(mapping, EntityMapping):
            raise TypeError("mapping must be an EntityMapping")
        if status not in {"verified", "quarantined", "rejected"}:
            raise ValueError("status must be verified, quarantined, or rejected")
        if status == "verified":
            if not evidence_reference or not reviewer_id or reviewed_at_utc is None:
                raise ValueError("verified mappings require evidence, reviewer and review time")
        elif reviewer_id is not None or reviewed_at_utc is not None:
            raise ValueError("review metadata is only valid for verified mappings")
        if evidence_reference is not None and (not isinstance(evidence_reference, str) or not evidence_reference.strip()):
            raise ValueError("evidence_reference must be non-empty when supplied")
        if reviewer_id is not None and (not isinstance(reviewer_id, str) or not reviewer_id.strip()):
            raise ValueError("reviewer_id must be non-empty when supplied")
        reviewed = _utc(reviewed_at_utc, "reviewed_at_utc") if reviewed_at_utc is not None else None
        p, c = mapping.provider_reference, mapping.canonical_identity
        payload = {
            "provider_key": p.key, "canonical_key": c.key,
            "mapping_version": mapping.mapping_version, "status": status,
            "evidence_reference": evidence_reference, "reviewer_id": reviewer_id,
            "reviewed_at_utc": reviewed,
        }
        fingerprint = _digest(payload)
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                existing = self._db.execute(
                    "SELECT decision_id,status FROM entity_mapping_decisions WHERE decision_fingerprint=?",
                    (fingerprint,),
                ).fetchone()
                if existing:
                    self._db.execute("COMMIT")
                    return {"status": "existing_decision_reused", "decision_id": existing["decision_id"]}
                if status == "verified":
                    conflict = self._db.execute(
                        """SELECT canonical_key FROM entity_mapping_decisions
                           WHERE provider_key=? AND status='verified' ORDER BY decision_id DESC LIMIT 1""",
                        (p.key,),
                    ).fetchone()
                    if conflict and conflict["canonical_key"] != c.key:
                        status = "quarantined"
                        payload["status"] = status
                        fingerprint = _digest(payload)
                cur = self._db.execute(
                    """INSERT INTO entity_mapping_decisions
                    (provider_key,canonical_key,provider_id,sport_id,entity_type,
                     provider_namespace,external_id,canonical_id,mapping_version,status,
                     evidence_reference,reviewer_id,reviewed_at_utc,decision_fingerprint)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (p.key,c.key,p.provider_id,p.sport_id,p.entity_type,p.provider_namespace,
                     p.external_id,c.canonical_id,mapping.mapping_version,status,
                     evidence_reference,reviewer_id,reviewed,fingerprint),
                )
                self._db.execute("COMMIT")
                return {"status": status, "decision_id": cur.lastrowid, "decision_fingerprint": fingerprint}
            except Exception:
                self._db.execute("ROLLBACK")
                raise

    def verified_mapping(self, reference: ProviderEntityReference) -> str | None:
        if not isinstance(reference, ProviderEntityReference):
            raise TypeError("reference must be a ProviderEntityReference")
        with self._lock:
            row = self._db.execute(
                """SELECT canonical_key FROM entity_mapping_decisions
                   WHERE provider_key=? AND status='verified'
                   ORDER BY decision_id DESC LIMIT 1""", (reference.key,)
            ).fetchone()
        return str(row["canonical_key"]) if row else None

    def decisions_for_provider(self, reference: ProviderEntityReference) -> list[dict[str, object]]:
        if not isinstance(reference, ProviderEntityReference):
            raise TypeError("reference must be a ProviderEntityReference")
        with self._lock:
            rows = self._db.execute(
                """SELECT decision_id,canonical_key,mapping_version,status,evidence_reference,
                          reviewer_id,reviewed_at_utc,decision_fingerprint,inserted_at_utc
                   FROM entity_mapping_decisions WHERE provider_key=? ORDER BY decision_id""",
                (reference.key,),
            ).fetchall()
        return [dict(row) for row in rows]
