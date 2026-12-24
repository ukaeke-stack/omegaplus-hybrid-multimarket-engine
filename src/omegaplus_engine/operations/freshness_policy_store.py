"""Durable, append-only storage for explicitly registered freshness policies."""
from __future__ import annotations

from datetime import datetime
import hashlib
import json
from pathlib import Path
import sqlite3
import threading
from typing import Mapping
from urllib.parse import quote

from .freshness_policy import FreshnessPolicy, FreshnessPolicyRegistry


def _json(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _payload(policy: FreshnessPolicy) -> dict[str, object]:
    return {
        "policy_id": policy.policy_id,
        "version": policy.version,
        "source": policy.source,
        "operation": policy.operation,
        "scope": dict(policy.scope),
        "freshness_seconds": policy.freshness_seconds,
        "valid_from_utc": policy.valid_from_utc.isoformat(),
        "valid_until_utc": (
            policy.valid_until_utc.isoformat()
            if policy.valid_until_utc is not None else None
        ),
        "evidence_ref": policy.evidence_ref,
        "policy_status": policy.policy_status,
        "approved_by": policy.approved_by,
        "approval_ref": policy.approval_ref,
    }


def _from_payload(value: str) -> FreshnessPolicy:
    item = json.loads(value)
    item["valid_from_utc"] = datetime.fromisoformat(item["valid_from_utc"])
    if item["valid_until_utc"] is not None:
        item["valid_until_utc"] = datetime.fromisoformat(item["valid_until_utc"])
    return FreshnessPolicy(**item)


class FreshnessPolicyStore:
    """SQLite persistence; registration is append-only and reads can be read-only."""

    def __init__(self, database: str | Path = ":memory:", *, read_only: bool = False):
        self._read_only = read_only
        self._lock = threading.RLock()
        if read_only:
            if str(database) == ":memory:":
                raise ValueError("read-only freshness policy store requires an existing file")
            path = Path(database)
            if not path.is_file():
                raise FileNotFoundError(str(path))
            uri = path.resolve().as_uri() + "?mode=ro"
            self._db = sqlite3.connect(uri, uri=True, check_same_thread=False)
        else:
            self._db = sqlite3.connect(str(database), check_same_thread=False)
            self._db.execute("""
                CREATE TABLE IF NOT EXISTS freshness_policies (
                    policy_id TEXT NOT NULL,
                    version INTEGER NOT NULL,
                    payload_json TEXT NOT NULL,
                    payload_sha256 TEXT NOT NULL,
                    registered_at_utc TEXT NOT NULL,
                    PRIMARY KEY (policy_id, version)
                )
            """)
            self._db.executescript("""
                CREATE TRIGGER IF NOT EXISTS freshness_policies_no_update
                BEFORE UPDATE ON freshness_policies
                BEGIN SELECT RAISE(ABORT, 'freshness policies are append-only'); END;
                CREATE TRIGGER IF NOT EXISTS freshness_policies_no_delete
                BEFORE DELETE ON freshness_policies
                BEGIN SELECT RAISE(ABORT, 'freshness policies are append-only'); END;
            """)
            self._db.commit()

    def register(self, policy: FreshnessPolicy, *, registered_at_utc: datetime) -> bool:
        if self._read_only:
            raise PermissionError("freshness policy store is read-only")
        if not isinstance(policy, FreshnessPolicy):
            raise TypeError("policy must be a FreshnessPolicy")
        if not isinstance(registered_at_utc, datetime):
            raise TypeError("registered_at_utc must be a datetime")
        if registered_at_utc.tzinfo is None or registered_at_utc.utcoffset() is None:
            raise ValueError("registered_at_utc must be timezone-aware")
        payload_json = _json(_payload(policy))
        digest = hashlib.sha256(payload_json.encode("utf-8")).hexdigest()
        recorded = registered_at_utc.astimezone(__import__("datetime").timezone.utc).isoformat()
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                row = self._db.execute(
                    "SELECT payload_sha256 FROM freshness_policies WHERE policy_id=? AND version=?",
                    (policy.policy_id, policy.version),
                ).fetchone()
                if row is not None:
                    if row[0] != digest:
                        raise ValueError("policy id/version already exists with conflicting evidence")
                    self._db.commit()
                    return False
                self._db.execute(
                    """INSERT INTO freshness_policies
                    (policy_id, version, payload_json, payload_sha256, registered_at_utc)
                    VALUES (?, ?, ?, ?, ?)""",
                    (policy.policy_id, policy.version, payload_json, digest, recorded),
                )
                self._db.commit()
                return True
            except Exception:
                self._db.rollback()
                raise

    def list_policies(
        self,
        *,
        source: str | None = None,
        operation: str | None = None,
        scope: Mapping[str, str] | None = None,
    ) -> list[FreshnessPolicy]:
        if source is not None and (not isinstance(source, str) or not source.strip()):
            raise ValueError("source must be a non-empty string when supplied")
        if operation is not None and (
            not isinstance(operation, str) or not operation.strip()
        ):
            raise ValueError("operation must be a non-empty string when supplied")
        if scope is not None and (
            not isinstance(scope, Mapping) or not scope
            or any(not isinstance(k, str) or not k.strip()
                   or not isinstance(v, str) or not v.strip()
                   for k, v in scope.items())
        ):
            raise ValueError("scope must be a non-empty mapping of non-empty strings")
        with self._lock:
            rows = self._db.execute(
                "SELECT payload_json FROM freshness_policies ORDER BY policy_id, version"
            ).fetchall()
        policies = [_from_payload(row[0]) for row in rows]
        return [
            item for item in policies
            if (source is None or item.source == source)
            and (operation is None or item.operation == operation)
            and (scope is None or dict(item.scope) == dict(scope))
        ]

    def resolve(
        self,
        *,
        source: str,
        operation: str,
        scope: Mapping[str, str],
        at_utc: datetime,
    ) -> FreshnessPolicy:
        return FreshnessPolicyRegistry(self.list_policies()).resolve(
            source=source, operation=operation, scope=scope, at_utc=at_utc
        )

    def close(self) -> None:
        with self._lock:
            self._db.close()
