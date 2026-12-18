"""Durable idempotent inbox for market-discovery training handoffs.

The discovery registry is an at-least-once producer. This inbox provides a
separate durable acceptance boundary: replaying the same contract is harmless,
while reusing its identity for changed content is rejected.
"""
from __future__ import annotations

from contextlib import closing
from dataclasses import asdict, is_dataclass
from datetime import date, datetime
import hashlib
import json
from pathlib import Path
import sqlite3
from typing import Any

from .discovery import DiscoveredMarket


class TrainingHandoffConflict(ValueError):
    """An idempotency identity was reused for different training content."""


def training_job_idempotency_key(contract_id: str) -> str:
    if not isinstance(contract_id, str) or not contract_id.strip():
        raise ValueError("contract_id must be non-empty")
    digest = hashlib.sha256(contract_id.encode("utf-8")).hexdigest()
    return f"omegaplus-training-v1:{digest}"


def _json_value(value: Any) -> Any:
    if isinstance(value, datetime):
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("training payload contains a naive datetime")
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if is_dataclass(value):
        return _json_value(asdict(value))
    if isinstance(value, dict):
        return {str(key): _json_value(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [_json_value(item) for item in value]
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    raise TypeError(f"unsupported training payload value: {type(value).__name__}")


class SQLiteTrainingInbox:
    """Persistent, content-bound deduplication boundary for training jobs.

    A successful accept commits the job before returning. The discovery-side
    queue may safely retry after a crash between this commit and its own
    dispatched acknowledgement. Exactly-once execution is not implied: workers
    consuming this inbox must separately make their effects idempotent.
    """

    def __init__(self, database_path: str | Path) -> None:
        self.path = str(database_path)
        if self.path == ":memory:":
            raise ValueError("durable file-backed SQLite storage is required")
        with closing(self._connect()) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS training_jobs (
                    idempotency_key TEXT PRIMARY KEY,
                    contract_id TEXT NOT NULL UNIQUE,
                    payload_sha256 TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
            """)

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA synchronous=FULL")
        return db

    def accept(
        self,
        market: DiscoveredMarket,
        *,
        idempotency_key: str | None = None,
    ) -> bool:
        contract_id = market.contract_id
        if not isinstance(contract_id, str) or not contract_id.strip():
            raise ValueError("market contract_id must be non-empty")
        key = idempotency_key or training_job_idempotency_key(contract_id)
        if not isinstance(key, str) or not key.strip():
            raise ValueError("idempotency_key must be non-empty")
        payload = _json_value(market)
        payload_json = json.dumps(
            payload, sort_keys=True, separators=(",", ":"), allow_nan=False
        )
        payload_digest = hashlib.sha256(payload_json.encode("utf-8")).hexdigest()

        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute(
                """SELECT idempotency_key,contract_id,payload_sha256
                   FROM training_jobs
                   WHERE idempotency_key=? OR contract_id=?""",
                (key, contract_id),
            ).fetchone()
            if existing is not None:
                if (
                    existing["idempotency_key"] != key
                    or existing["contract_id"] != contract_id
                    or existing["payload_sha256"] != payload_digest
                ):
                    db.rollback()
                    raise TrainingHandoffConflict(
                        "training idempotency identity conflicts with accepted content"
                    )
                db.commit()
                return False
            db.execute(
                """INSERT INTO training_jobs
                   (idempotency_key,contract_id,payload_sha256,payload_json)
                   VALUES(?,?,?,?)""",
                (key, contract_id, payload_digest, payload_json),
            )
            db.commit()
            return True

    def __call__(self, market: DiscoveredMarket) -> bool:
        """Compatibility callable for existing discovery training_dispatch hooks."""
        return self.accept(market)

    def list_jobs(self, *, status: str | None = None) -> tuple[dict[str, Any], ...]:
        query = "SELECT * FROM training_jobs"
        params: tuple[Any, ...] = ()
        if status is not None:
            query += " WHERE status=?"
            params = (status,)
        query += " ORDER BY created_at,idempotency_key"
        with closing(self._connect()) as db:
            rows = db.execute(query, params).fetchall()
        return tuple(dict(row) for row in rows)
