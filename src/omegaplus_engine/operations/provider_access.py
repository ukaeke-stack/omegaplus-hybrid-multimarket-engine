"""Append-only provider access and account-capability evidence ledger.

Records are observations supplied by an authorized adapter or operator. This
module makes no provider requests and does not determine licensing or legal rights.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import threading

_ACCESS_STATUSES = frozenset({
    "connected", "unauthorized", "rate_limited", "unavailable",
    "not_configured", "unknown", "disabled",
})


def _utc(value: datetime, field: str) -> datetime:
    if not isinstance(value, datetime):
        raise TypeError(f"{field} must be a datetime")
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc)


def _json(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


@dataclass(frozen=True, slots=True)
class ProviderAccessEvidence:
    """One immutable, account-scoped provider capability observation."""

    evidence_id: str
    provider_id: str
    account_scope_ref: str
    capability: str
    access_status: str
    observed_at_utc: datetime
    source: str
    evidence_ref: str
    valid_until_utc: datetime | None = None
    quota_limit: int | None = None
    quota_period: str | None = None

    def __post_init__(self) -> None:
        for field in (
            "evidence_id", "provider_id", "account_scope_ref", "capability",
            "source", "evidence_ref",
        ):
            value = getattr(self, field)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{field} must be a non-empty string")
        if not isinstance(self.access_status, str) or self.access_status not in _ACCESS_STATUSES:
            raise ValueError("unsupported provider access status")
        observed = _utc(self.observed_at_utc, "observed_at_utc")
        object.__setattr__(self, "observed_at_utc", observed)
        if self.valid_until_utc is not None:
            valid_until = _utc(self.valid_until_utc, "valid_until_utc")
            if valid_until <= observed:
                raise ValueError("valid_until_utc must be later than observed_at_utc")
            object.__setattr__(self, "valid_until_utc", valid_until)
        if self.quota_limit is not None:
            if (
                isinstance(self.quota_limit, bool)
                or not isinstance(self.quota_limit, int)
                or self.quota_limit < 0
            ):
                raise ValueError("quota_limit must be a non-negative integer")
            if not isinstance(self.quota_period, str) or not self.quota_period.strip():
                raise ValueError("quota_period is required when quota_limit is supplied")
        elif self.quota_period is not None:
            raise ValueError("quota_period requires quota_limit")


def _payload(evidence: ProviderAccessEvidence) -> dict[str, object]:
    return {
        "evidence_id": evidence.evidence_id,
        "provider_id": evidence.provider_id,
        "account_scope_ref": evidence.account_scope_ref,
        "capability": evidence.capability,
        "access_status": evidence.access_status,
        "observed_at_utc": evidence.observed_at_utc.isoformat().replace("+00:00", "Z"),
        "source": evidence.source,
        "evidence_ref": evidence.evidence_ref,
        "valid_until_utc": (
            evidence.valid_until_utc.isoformat().replace("+00:00", "Z")
            if evidence.valid_until_utc else None
        ),
        "quota_limit": evidence.quota_limit,
        "quota_period": evidence.quota_period,
    }


def _fingerprint(evidence: ProviderAccessEvidence) -> str:
    return hashlib.sha256(_json(_payload(evidence)).encode("utf-8")).hexdigest()


class ProviderAccessEvidenceStore:
    """SQLite append-only evidence store with exact replay and read-only access."""

    def __init__(self, database: str | Path = ":memory:", *, read_only: bool = False):
        self._read_only = read_only
        if read_only:
            if str(database) == ":memory:":
                raise ValueError("read-only mode requires an existing file-backed database")
            path = Path(database).expanduser().resolve()
            if not path.is_file():
                raise FileNotFoundError(f"provider access evidence database does not exist: {path}")
            target = path.as_uri() + "?mode=ro"
        else:
            target = str(database)
        self._db = sqlite3.connect(
            target, uri=read_only, check_same_thread=False, isolation_level=None
        )
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys = ON")
        if not read_only and str(database) != ":memory:":
            self._db.execute("PRAGMA journal_mode = WAL")
        self._lock = threading.RLock()
        if not read_only:
            self._db.executescript("""
                CREATE TABLE IF NOT EXISTS provider_access_evidence (
                    evidence_id TEXT PRIMARY KEY,
                    provider_id TEXT NOT NULL,
                    account_scope_ref TEXT NOT NULL,
                    capability TEXT NOT NULL,
                    access_status TEXT NOT NULL CHECK(access_status IN (
                        'connected','unauthorized','rate_limited','unavailable',
                        'not_configured','unknown','disabled'
                    )),
                    observed_at_utc TEXT NOT NULL,
                    source TEXT NOT NULL,
                    evidence_ref TEXT NOT NULL,
                    valid_until_utc TEXT,
                    quota_limit INTEGER CHECK(quota_limit IS NULL OR quota_limit >= 0),
                    quota_period TEXT,
                    evidence_fingerprint TEXT NOT NULL,
                    CHECK(
                        (quota_limit IS NULL AND quota_period IS NULL)
                        OR
                        (quota_limit IS NOT NULL AND quota_period IS NOT NULL)
                    )
                );
                CREATE INDEX IF NOT EXISTS idx_provider_access_scope_time
                    ON provider_access_evidence(
                        provider_id, account_scope_ref, capability, observed_at_utc DESC
                    );
                CREATE INDEX IF NOT EXISTS idx_provider_access_status_time
                    ON provider_access_evidence(access_status, observed_at_utc DESC);
                CREATE TRIGGER IF NOT EXISTS provider_access_no_update
                    BEFORE UPDATE ON provider_access_evidence
                    BEGIN SELECT RAISE(ABORT, 'provider access evidence is append-only'); END;
                CREATE TRIGGER IF NOT EXISTS provider_access_no_delete
                    BEFORE DELETE ON provider_access_evidence
                    BEGIN SELECT RAISE(ABORT, 'provider access evidence is append-only'); END;
            """)

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def append(self, evidence: ProviderAccessEvidence) -> bool:
        """Append evidence; exact evidence-ID replay is idempotent, conflicts fail closed."""
        if self._read_only:
            raise PermissionError("provider access evidence store is read-only")
        if not isinstance(evidence, ProviderAccessEvidence):
            raise TypeError("evidence must be a ProviderAccessEvidence")
        payload = _payload(evidence)
        fingerprint = _fingerprint(evidence)
        values = (
            evidence.evidence_id, evidence.provider_id, evidence.account_scope_ref,
            evidence.capability, evidence.access_status, payload["observed_at_utc"],
            evidence.source, evidence.evidence_ref, payload["valid_until_utc"],
            evidence.quota_limit, evidence.quota_period, fingerprint,
        )
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                existing = self._db.execute(
                    "SELECT evidence_fingerprint FROM provider_access_evidence WHERE evidence_id=?",
                    (evidence.evidence_id,),
                ).fetchone()
                if existing:
                    if existing["evidence_fingerprint"] != fingerprint:
                        raise ValueError("evidence_id replayed with conflicting content")
                    self._db.execute("COMMIT")
                    return False
                self._db.execute(
                    """INSERT INTO provider_access_evidence (
                        evidence_id, provider_id, account_scope_ref, capability,
                        access_status, observed_at_utc, source, evidence_ref,
                        valid_until_utc, quota_limit, quota_period, evidence_fingerprint
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    values,
                )
                self._db.execute("COMMIT")
                return True
            except Exception:
                self._db.execute("ROLLBACK")
                raise

    @staticmethod
    def _row(row: sqlite3.Row) -> dict[str, object]:
        return {
            "evidence_id": row["evidence_id"],
            "provider_id": row["provider_id"],
            "account_scope_ref": row["account_scope_ref"],
            "capability": row["capability"],
            "access_status": row["access_status"],
            "observed_at_utc": row["observed_at_utc"],
            "source": row["source"],
            "evidence_ref": row["evidence_ref"],
            "valid_until_utc": row["valid_until_utc"],
            "quota_limit": row["quota_limit"],
            "quota_period": row["quota_period"],
        }

    def list_evidence(
        self, *, provider_id: str | None = None,
        account_scope_ref: str | None = None, capability: str | None = None,
        access_status: str | None = None, limit: int = 100, offset: int = 0,
    ) -> dict[str, object]:
        for name, value in (
            ("provider_id", provider_id),
            ("account_scope_ref", account_scope_ref),
            ("capability", capability),
            ("access_status", access_status),
        ):
            if value is not None and (not isinstance(value, str) or not value.strip()):
                raise ValueError(f"{name} must be a non-empty string when supplied")
        if access_status is not None and access_status not in _ACCESS_STATUSES:
            raise ValueError("unsupported provider access status")
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 500:
            raise ValueError("limit must be an integer from 1 to 500")
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            raise ValueError("offset must be a non-negative integer")
        clauses, params = [], []
        for column, value in (
            ("provider_id", provider_id),
            ("account_scope_ref", account_scope_ref),
            ("capability", capability),
            ("access_status", access_status),
        ):
            if value is not None:
                clauses.append(f"{column}=?")
                params.append(value)
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        with self._lock:
            total = int(self._db.execute(
                "SELECT COUNT(*) FROM provider_access_evidence" + where, params
            ).fetchone()[0])
            rows = self._db.execute(
                "SELECT * FROM provider_access_evidence" + where
                + " ORDER BY observed_at_utc DESC, evidence_id DESC LIMIT ? OFFSET ?",
                (*params, limit, offset),
            ).fetchall()
        items = [self._row(row) for row in rows]
        return {
            "total": total, "returned": len(items), "limit": limit,
            "offset": offset, "items": items,
            "interpretation": "account_scoped_provider_access_evidence_not_legal_rights_or_prediction_readiness",
        }
