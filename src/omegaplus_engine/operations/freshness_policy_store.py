"""Append-only SQLite persistence for exact-scope freshness policies.

This is a policy registry, not a telemetry collector. It stores caller-supplied
policy evidence and never creates observations or infers source health.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import threading
from typing import Mapping

from .freshness_policy import FreshnessPolicy, FreshnessPolicyRegistry


_REQUIRED_COLUMNS = frozenset({
    "policy_id", "version", "source", "operation", "scope_json",
    "freshness_seconds", "valid_from_utc", "valid_until_utc",
    "evidence_ref", "policy_status", "approved_by", "approval_ref",
    "policy_fingerprint",
})


def _json(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _fingerprint(policy: FreshnessPolicy) -> str:
    payload = {
        "policy_id": policy.policy_id,
        "version": policy.version,
        "source": policy.source,
        "operation": policy.operation,
        "scope": dict(policy.scope),
        "freshness_seconds": policy.freshness_seconds,
        "valid_from_utc": policy.valid_from_utc.isoformat().replace("+00:00", "Z"),
        "valid_until_utc": (
            policy.valid_until_utc.isoformat().replace("+00:00", "Z")
            if policy.valid_until_utc else None
        ),
        "evidence_ref": policy.evidence_ref,
        "policy_status": policy.policy_status,
        "approved_by": policy.approved_by,
        "approval_ref": policy.approval_ref,
    }
    return hashlib.sha256(_json(payload).encode("utf-8")).hexdigest()


class FreshnessPolicyStore:
    """Immutable policy versions with exact-scope resolution and read-only mode."""

    def __init__(self, database: str | Path = ":memory:", *, read_only: bool = False):
        self._read_only = read_only
        if read_only:
            if str(database) == ":memory:":
                raise ValueError("read-only mode requires an existing file-backed database")
            path = Path(database).expanduser().resolve()
            if not path.is_file():
                raise FileNotFoundError(f"freshness policy database does not exist: {path}")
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
                CREATE TABLE IF NOT EXISTS freshness_policies (
                    policy_id TEXT NOT NULL,
                    version INTEGER NOT NULL CHECK(version > 0),
                    source TEXT NOT NULL,
                    operation TEXT NOT NULL,
                    scope_json TEXT NOT NULL,
                    freshness_seconds INTEGER NOT NULL CHECK(freshness_seconds > 0),
                    valid_from_utc TEXT NOT NULL,
                    valid_until_utc TEXT,
                    evidence_ref TEXT NOT NULL,
                    policy_status TEXT NOT NULL CHECK(policy_status IN ('provisional','approved')),
                    approved_by TEXT,
                    approval_ref TEXT,
                    policy_fingerprint TEXT NOT NULL,
                    PRIMARY KEY(policy_id, version),
                    CHECK(
                        (policy_status='provisional' AND approved_by IS NULL AND approval_ref IS NULL)
                        OR
                        (policy_status='approved' AND approved_by IS NOT NULL AND approval_ref IS NOT NULL)
                    )
                );
                CREATE INDEX IF NOT EXISTS idx_freshness_policy_lookup
                    ON freshness_policies(source, operation, valid_from_utc);
                CREATE TRIGGER IF NOT EXISTS freshness_policies_no_update
                    BEFORE UPDATE ON freshness_policies
                    BEGIN SELECT RAISE(ABORT, 'freshness policy versions are immutable'); END;
                CREATE TRIGGER IF NOT EXISTS freshness_policies_no_delete
                    BEFORE DELETE ON freshness_policies
                    BEGIN SELECT RAISE(ABORT, 'freshness policy versions are immutable'); END;
            """)
        table_info = self._db.execute(
            "PRAGMA table_info(freshness_policies)"
        ).fetchall()
        columns = {row["name"] for row in table_info}
        missing = sorted(_REQUIRED_COLUMNS - columns)
        primary_key = {
            row["name"]: row["pk"] for row in table_info if row["pk"]
        }
        triggers = {
            row["name"]: row["sql"] or ""
            for row in self._db.execute(
                "SELECT name, sql FROM sqlite_master "
                "WHERE type='trigger' AND tbl_name='freshness_policies'"
            )
        }
        missing_triggers = sorted({
            "freshness_policies_no_update",
            "freshness_policies_no_delete",
        } - set(triggers))
        if (
            missing
            or primary_key != {"policy_id": 1, "version": 2}
            or missing_triggers
        ):
            self._db.close()
            details = []
            if missing:
                details.append("missing columns: " + ", ".join(missing))
            if primary_key != {"policy_id": 1, "version": 2}:
                details.append("invalid composite primary key")
            if missing_triggers:
                details.append("missing append-only triggers: " + ", ".join(missing_triggers))
            raise sqlite3.OperationalError(
                "freshness policy schema is incompatible; " + "; ".join(details)
            )
        if (
            "BEFORE UPDATE ON freshness_policies" not in triggers["freshness_policies_no_update"]
            or "BEFORE DELETE ON freshness_policies" not in triggers["freshness_policies_no_delete"]
        ):
            self._db.close()
            raise sqlite3.OperationalError(
                "freshness policy schema is incompatible; append-only triggers are invalid"
            )

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def register(self, policy: FreshnessPolicy) -> bool:
        """Append a policy version; exact replay is idempotent, conflicts fail closed."""
        if self._read_only:
            raise PermissionError("freshness policy store is read-only")
        if not isinstance(policy, FreshnessPolicy):
            raise TypeError("policy must be a FreshnessPolicy")
        fingerprint = _fingerprint(policy)
        values = (
            policy.policy_id, policy.version, policy.source, policy.operation,
            _json(dict(policy.scope)), policy.freshness_seconds,
            policy.valid_from_utc.isoformat().replace("+00:00", "Z"),
            policy.valid_until_utc.isoformat().replace("+00:00", "Z")
            if policy.valid_until_utc else None,
            policy.evidence_ref, policy.policy_status, policy.approved_by,
            policy.approval_ref, fingerprint,
        )
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                row = self._db.execute(
                    "SELECT policy_fingerprint FROM freshness_policies WHERE policy_id=? AND version=?",
                    (policy.policy_id, policy.version),
                ).fetchone()
                if row:
                    if row["policy_fingerprint"] != fingerprint:
                        raise ValueError("policy id/version already exists with conflicting content")
                    self._db.execute("COMMIT")
                    return False
                self._db.execute(
                    """INSERT INTO freshness_policies (
                        policy_id, version, source, operation, scope_json,
                        freshness_seconds, valid_from_utc, valid_until_utc,
                        evidence_ref, policy_status, approved_by, approval_ref,
                        policy_fingerprint
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    values,
                )
                self._db.execute("COMMIT")
                return True
            except Exception:
                self._db.execute("ROLLBACK")
                raise

    @staticmethod
    def _row(row: sqlite3.Row) -> FreshnessPolicy:
        start = datetime.fromisoformat(row["valid_from_utc"].replace("Z", "+00:00"))
        end = (
            datetime.fromisoformat(row["valid_until_utc"].replace("Z", "+00:00"))
            if row["valid_until_utc"] else None
        )
        policy = FreshnessPolicy(
            policy_id=row["policy_id"],
            version=row["version"],
            source=row["source"],
            operation=row["operation"],
            scope=json.loads(row["scope_json"]),
            freshness_seconds=row["freshness_seconds"],
            valid_from_utc=start,
            valid_until_utc=end,
            evidence_ref=row["evidence_ref"],
            policy_status=row["policy_status"],
            approved_by=row["approved_by"],
            approval_ref=row["approval_ref"],
        )
        if _fingerprint(policy) != row["policy_fingerprint"]:
            raise sqlite3.IntegrityError(
                "freshness policy fingerprint does not match stored policy content"
            )
        return policy

    def list_policies(
        self, *, source: str | None = None, operation: str | None = None,
        limit: int = 100, offset: int = 0,
    ) -> dict[str, object]:
        for name, value in (("source", source), ("operation", operation)):
            if value is not None and (not isinstance(value, str) or not value.strip()):
                raise ValueError(f"{name} must be a non-empty string when supplied")
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 500:
            raise ValueError("limit must be an integer from 1 to 500")
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            raise ValueError("offset must be a non-negative integer")
        clauses, params = [], []
        if source is not None:
            clauses.append("source=?")
            params.append(source)
        if operation is not None:
            clauses.append("operation=?")
            params.append(operation)
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        with self._lock:
            total = int(self._db.execute(
                "SELECT COUNT(*) FROM freshness_policies" + where, params
            ).fetchone()[0])
            rows = self._db.execute(
                "SELECT * FROM freshness_policies" + where
                + " ORDER BY source, operation, policy_id, version DESC LIMIT ? OFFSET ?",
                (*params, limit, offset),
            ).fetchall()
        return {
            "total": total,
            "limit": limit,
            "offset": offset,
            "items": [
                {
                    "policy_id": item.policy_id,
                    "version": item.version,
                    "source": item.source,
                    "operation": item.operation,
                    "scope": dict(item.scope),
                    "freshness_seconds": item.freshness_seconds,
                    "valid_from_utc": item.valid_from_utc.isoformat().replace("+00:00", "Z"),
                    "valid_until_utc": (
                        item.valid_until_utc.isoformat().replace("+00:00", "Z")
                        if item.valid_until_utc else None
                    ),
                    "evidence_ref": item.evidence_ref,
                    "policy_status": item.policy_status,
                    "approved_by": item.approved_by,
                    "approval_ref": item.approval_ref,
                }
                for item in (self._row(row) for row in rows)
            ],
        }

    def resolve(
        self, *, source: str, operation: str, scope: Mapping[str, str],
        at_utc: datetime,
    ) -> FreshnessPolicy:
        if not isinstance(source, str) or not source.strip():
            raise ValueError("source must be a non-empty string")
        if not isinstance(operation, str) or not operation.strip():
            raise ValueError("operation must be a non-empty string")
        if not isinstance(scope, Mapping) or not scope:
            raise ValueError("scope must be a non-empty mapping")
        scope_values = dict(scope)
        if any(
            not isinstance(key, str) or not key.strip()
            or not isinstance(value, str) or not value.strip()
            for key, value in scope_values.items()
        ):
            raise ValueError("scope keys and values must be non-empty strings")
        if not isinstance(at_utc, datetime):
            raise TypeError("at_utc must be a datetime")
        if at_utc.tzinfo is None or at_utc.utcoffset() is None:
            raise ValueError("at_utc must be timezone-aware")
        scope_json = _json(scope_values)
        with self._lock:
            rows = self._db.execute(
                """SELECT * FROM freshness_policies
                   WHERE source=? AND operation=? AND scope_json=?
                   ORDER BY policy_id, version""",
                (source, operation, scope_json),
            ).fetchall()
        registry = FreshnessPolicyRegistry(self._row(row) for row in rows)
        return registry.resolve(
            source=source, operation=operation, scope=scope, at_utc=at_utc
        )
