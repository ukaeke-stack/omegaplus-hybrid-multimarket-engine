"""Append-only storage for unresolved provider entity identity observations.

This ledger preserves provider IDs and labels without asserting canonical
identity. It is separate from reviewed EntityMappingStore decisions.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import threading

from omegaplus_engine.sports.identity import ProviderEntityReference


class ProviderEntityCandidateStore:
    """Persist provider identity observations until a reviewer maps them."""

    def __init__(self, database: str | Path = ":memory:") -> None:
        self._db = sqlite3.connect(str(database), check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        if str(database) != ":memory:":
            self._db.execute("PRAGMA journal_mode=WAL")
        self._db.executescript("""
            CREATE TABLE IF NOT EXISTS provider_entity_candidates (
                candidate_id INTEGER PRIMARY KEY AUTOINCREMENT,
                provider_key TEXT NOT NULL,
                provider_id TEXT NOT NULL,
                sport_id TEXT NOT NULL,
                entity_type TEXT NOT NULL,
                provider_namespace TEXT NOT NULL,
                external_id TEXT NOT NULL,
                display_name TEXT NOT NULL,
                source_fixture_id TEXT NOT NULL,
                evidence_reference TEXT NOT NULL,
                observed_at_utc TEXT NOT NULL,
                fingerprint TEXT NOT NULL UNIQUE
            );
            CREATE INDEX IF NOT EXISTS idx_provider_entity_candidates_key
                ON provider_entity_candidates(provider_key, candidate_id);
            CREATE TRIGGER IF NOT EXISTS provider_entity_candidates_no_update
                BEFORE UPDATE ON provider_entity_candidates
                BEGIN SELECT RAISE(ABORT, 'provider entity candidates are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS provider_entity_candidates_no_delete
                BEFORE DELETE ON provider_entity_candidates
                BEGIN SELECT RAISE(ABORT, 'provider entity candidates are append-only'); END;
        """)

    def record(
        self, reference: ProviderEntityReference, *, display_name: str,
        source_fixture_id: str, evidence_reference: str,
        observed_at_utc: datetime,
    ) -> dict[str, object]:
        if not isinstance(reference, ProviderEntityReference):
            raise TypeError("reference must be a ProviderEntityReference")
        for field, value in (("display_name", display_name), ("source_fixture_id", source_fixture_id), ("evidence_reference", evidence_reference)):
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{field} must be non-empty")
        if not isinstance(observed_at_utc, datetime) or observed_at_utc.tzinfo is None or observed_at_utc.utcoffset() is None:
            raise ValueError("observed_at_utc must be timezone-aware")
        observed = observed_at_utc.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
        payload = {
            "provider_key": reference.key, "display_name": display_name.strip(),
            "source_fixture_id": source_fixture_id.strip(),
            "evidence_reference": evidence_reference.strip(), "observed_at_utc": observed,
        }
        fingerprint = hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        with self._lock:
            cur = self._db.execute("""INSERT OR IGNORE INTO provider_entity_candidates
                (provider_key,provider_id,sport_id,entity_type,provider_namespace,external_id,
                 display_name,source_fixture_id,evidence_reference,observed_at_utc,fingerprint)
                VALUES (?,?,?,?,?,?,?,?,?,?,?)""", (
                reference.key, reference.provider_id, reference.sport_id, reference.entity_type,
                reference.provider_namespace, reference.external_id, display_name.strip(),
                source_fixture_id.strip(), evidence_reference.strip(), observed, fingerprint,
            ))
            row = self._db.execute("SELECT candidate_id FROM provider_entity_candidates WHERE fingerprint=?", (fingerprint,)).fetchone()
        return {"status": "candidate_recorded" if cur.rowcount else "existing_candidate_reused", "candidate_id": row["candidate_id"], "fingerprint": fingerprint}

    def get_candidate(self, candidate_id: int) -> dict[str, object] | None:
        """Return one immutable candidate observation by its local ledger ID."""
        if isinstance(candidate_id, bool) or not isinstance(candidate_id, int) or candidate_id <= 0:
            raise ValueError("candidate_id must be a positive integer")
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM provider_entity_candidates WHERE candidate_id=?",
                (candidate_id,),
            ).fetchone()
        return dict(row) if row else None

    def candidates_for_scope(
        self, *, provider_id: str, sport_id: str,
        provider_namespace: str,
    ) -> list[dict[str, object]]:
        """Return immutable candidate observations for one provider namespace."""
        for field, value in (("provider_id", provider_id), ("sport_id", sport_id),
                             ("provider_namespace", provider_namespace)):
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{field} must be non-empty")
        with self._lock:
            rows = self._db.execute(
                """SELECT * FROM provider_entity_candidates
                   WHERE provider_id=? AND sport_id=? AND provider_namespace=?
                   ORDER BY candidate_id""",
                (provider_id.strip(), sport_id.strip(), provider_namespace.strip()),
            ).fetchall()
        return [dict(row) for row in rows]

    def candidates_page_with_more(
        self, *, provider_id: str, sport_id: str, provider_namespace: str,
        after_candidate_id: int = 0, limit: int = 50,
    ) -> tuple[list[dict[str, object]], bool]:
        """Return one bounded page and its continuation flag from one SQL snapshot."""
        for field, value in (("provider_id", provider_id), ("sport_id", sport_id),
                             ("provider_namespace", provider_namespace)):
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{field} must be non-empty")
        if (isinstance(after_candidate_id, bool) or not isinstance(after_candidate_id, int)
                or after_candidate_id < 0):
            raise ValueError("after_candidate_id must be a non-negative integer")
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
            raise ValueError("limit must be an integer from 1 to 100")
        with self._lock:
            rows = self._db.execute(
                """SELECT * FROM provider_entity_candidates
                   WHERE provider_id=? AND sport_id=? AND provider_namespace=?
                     AND candidate_id>?
                   ORDER BY candidate_id LIMIT ?""",
                (provider_id.strip(), sport_id.strip(), provider_namespace.strip(),
                 after_candidate_id, limit + 1),
            ).fetchall()
        has_more = len(rows) > limit
        return [dict(row) for row in rows[:limit]], has_more

    def candidates_page(
        self, *, provider_id: str, sport_id: str, provider_namespace: str,
        after_candidate_id: int = 0, limit: int = 50,
    ) -> list[dict[str, object]]:
        """Return a bounded, stable page within one provider/sport namespace."""
        rows, _ = self.candidates_page_with_more(
            provider_id=provider_id, sport_id=sport_id,
            provider_namespace=provider_namespace,
            after_candidate_id=after_candidate_id, limit=limit,
        )
        return rows

    def has_candidates_after(
        self, *, provider_id: str, sport_id: str, provider_namespace: str,
        after_candidate_id: int,
    ) -> bool:
        """Check whether another candidate exists after a scoped cursor."""
        for field, value in (("provider_id", provider_id), ("sport_id", sport_id),
                             ("provider_namespace", provider_namespace)):
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{field} must be non-empty")
        if (isinstance(after_candidate_id, bool) or not isinstance(after_candidate_id, int)
                or after_candidate_id < 0):
            raise ValueError("after_candidate_id must be a non-negative integer")
        with self._lock:
            row = self._db.execute(
                """SELECT 1 FROM provider_entity_candidates
                   WHERE provider_id=? AND sport_id=? AND provider_namespace=?
                     AND candidate_id>? LIMIT 1""",
                (provider_id.strip(), sport_id.strip(), provider_namespace.strip(),
                 after_candidate_id),
            ).fetchone()
        return row is not None

    def candidates_for_provider(self, reference: ProviderEntityReference) -> list[dict[str, object]]:
        if not isinstance(reference, ProviderEntityReference):
            raise TypeError("reference must be a ProviderEntityReference")
        with self._lock:
            rows = self._db.execute("SELECT * FROM provider_entity_candidates WHERE provider_key=? ORDER BY candidate_id", (reference.key,)).fetchall()
        return [dict(row) for row in rows]

    def candidate_count(self) -> int:
        with self._lock:
            return int(self._db.execute("SELECT COUNT(*) FROM provider_entity_candidates").fetchone()[0])

    def close(self) -> None:
        with self._lock:
            self._db.close()
