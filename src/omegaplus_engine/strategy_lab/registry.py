"""SQLite-backed append-only registry for strategy research evidence.

Writes are idempotent for byte-equivalent canonical payloads. Conflicting
replays fail closed. Database triggers prohibit UPDATE and DELETE operations.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
from dataclasses import asdict, is_dataclass
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any

from .contracts import ExperimentManifest, FoldResult, PromotionDecision


class RegistryConflictError(ValueError):
    """An idempotency key was reused with different evidence."""


def _json_default(value: Any) -> Any:
    if isinstance(value, datetime):
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("registry timestamps must be timezone-aware")
        return value.isoformat()
    if isinstance(value, Enum):
        return value.value
    if is_dataclass(value):
        return asdict(value)
    raise TypeError(f"unsupported registry value: {type(value).__name__}")


def _canonical(value: Any) -> str:
    return json.dumps(value, default=_json_default, sort_keys=True,
                      separators=(",", ":"), allow_nan=False)


def _fingerprint(payload: str) -> str:
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class ExperimentRegistry:
    """Append-only persistence for manifests, fold results and decisions."""

    def __init__(self, database: str | Path = "omegaplus_experiments.sqlite3") -> None:
        self._lock = threading.RLock()
        self._connection = sqlite3.connect(str(database), check_same_thread=False)
        self._connection.row_factory = sqlite3.Row
        with self._lock:
            self._connection.execute("PRAGMA foreign_keys = ON")
            self._connection.execute("PRAGMA busy_timeout = 5000")
            self._initialize()

    def _initialize(self) -> None:
        self._connection.executescript("""
            CREATE TABLE IF NOT EXISTS experiments (
                experiment_id TEXT PRIMARY KEY,
                market_id TEXT NOT NULL,
                created_at TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                payload_sha256 TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS fold_results (
                experiment_id TEXT NOT NULL REFERENCES experiments(experiment_id),
                fold_id TEXT NOT NULL,
                market_id TEXT NOT NULL,
                evaluated_at TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                payload_sha256 TEXT NOT NULL,
                PRIMARY KEY (experiment_id, fold_id)
            );
            CREATE TABLE IF NOT EXISTS promotion_decisions (
                event_id TEXT PRIMARY KEY,
                experiment_id TEXT NOT NULL REFERENCES experiments(experiment_id),
                state TEXT NOT NULL,
                decided_at TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                payload_sha256 TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_experiments_market_created
                ON experiments(market_id, created_at);
            CREATE INDEX IF NOT EXISTS idx_decisions_experiment_time
                ON promotion_decisions(experiment_id, decided_at);
            CREATE TRIGGER IF NOT EXISTS experiments_no_update
                BEFORE UPDATE ON experiments BEGIN
                    SELECT RAISE(ABORT, 'experiment records are append-only');
                END;
            CREATE TRIGGER IF NOT EXISTS experiments_no_delete
                BEFORE DELETE ON experiments BEGIN
                    SELECT RAISE(ABORT, 'experiment records are append-only');
                END;
            CREATE TRIGGER IF NOT EXISTS fold_results_no_update
                BEFORE UPDATE ON fold_results BEGIN
                    SELECT RAISE(ABORT, 'fold results are append-only');
                END;
            CREATE TRIGGER IF NOT EXISTS fold_results_no_delete
                BEFORE DELETE ON fold_results BEGIN
                    SELECT RAISE(ABORT, 'fold results are append-only');
                END;
            CREATE TRIGGER IF NOT EXISTS decisions_no_update
                BEFORE UPDATE ON promotion_decisions BEGIN
                    SELECT RAISE(ABORT, 'promotion decisions are append-only');
                END;
            CREATE TRIGGER IF NOT EXISTS decisions_no_delete
                BEFORE DELETE ON promotion_decisions BEGIN
                    SELECT RAISE(ABORT, 'promotion decisions are append-only');
                END;
        """)

    def close(self) -> None:
        with self._lock:
            self._connection.close()

    def __enter__(self) -> "ExperimentRegistry":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def register_experiment(self, manifest: ExperimentManifest) -> bool:
        """Insert a manifest; return False for an identical replay."""
        if not isinstance(manifest, ExperimentManifest):
            raise TypeError("manifest must be an ExperimentManifest")
        payload = _canonical(manifest)
        digest = _fingerprint(payload)
        values = (manifest.experiment_id, manifest.candidate.market_id,
                  manifest.created_at.isoformat(), payload, digest)
        with self._lock, self._connection:
            existing = self._connection.execute(
                "SELECT payload_sha256 FROM experiments WHERE experiment_id = ?",
                (manifest.experiment_id,),
            ).fetchone()
            if existing:
                if existing["payload_sha256"] == digest:
                    return False
                raise RegistryConflictError(
                    f"experiment_id {manifest.experiment_id!r} already has different content"
                )
            self._connection.execute(
                """INSERT INTO experiments
                   (experiment_id, market_id, created_at, payload_json, payload_sha256)
                   VALUES (?, ?, ?, ?, ?)""", values
            )
            return True

    def append_fold_result(self, result: FoldResult) -> bool:
        """Append one fold result; identical retries are harmless."""
        if not isinstance(result, FoldResult):
            raise TypeError("result must be a FoldResult")
        payload = _canonical(result)
        digest = _fingerprint(payload)
        with self._lock, self._connection:
            experiment = self._connection.execute(
                "SELECT market_id FROM experiments WHERE experiment_id = ?",
                (result.experiment_id,),
            ).fetchone()
            if experiment is None:
                raise KeyError(f"unknown experiment_id: {result.experiment_id}")
            if experiment["market_id"] != result.market_id:
                raise ValueError("fold result market_id does not match experiment market")
            existing = self._connection.execute(
                """SELECT payload_sha256 FROM fold_results
                   WHERE experiment_id = ? AND fold_id = ?""",
                (result.experiment_id, result.fold_id),
            ).fetchone()
            if existing:
                if existing["payload_sha256"] == digest:
                    return False
                raise RegistryConflictError(
                    f"fold {result.fold_id!r} already has different evidence"
                )
            self._connection.execute(
                """INSERT INTO fold_results
                   (experiment_id, fold_id, market_id, evaluated_at, payload_json, payload_sha256)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (result.experiment_id, result.fold_id, result.market_id,
                 result.evaluated_at.isoformat(), payload, digest),
            )
            return True

    def append_decision(self, decision: PromotionDecision) -> bool:
        """Append a decision event; never overwrites earlier decisions."""
        if not isinstance(decision, PromotionDecision):
            raise TypeError("decision must be a PromotionDecision")
        payload = _canonical(decision)
        digest = _fingerprint(payload)
        event_id = digest
        with self._lock, self._connection:
            exists = self._connection.execute(
                "SELECT 1 FROM experiments WHERE experiment_id = ?",
                (decision.experiment_id,),
            ).fetchone()
            if exists is None:
                raise KeyError(f"unknown experiment_id: {decision.experiment_id}")
            existing = self._connection.execute(
                "SELECT payload_sha256 FROM promotion_decisions WHERE event_id = ?",
                (event_id,),
            ).fetchone()
            if existing:
                return False
            self._connection.execute(
                """INSERT INTO promotion_decisions
                   (event_id, experiment_id, state, decided_at, payload_json, payload_sha256)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (event_id, decision.experiment_id, decision.state.value,
                 decision.decided_at.isoformat(), payload, digest),
            )
            return True

    def get_experiment(self, experiment_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._connection.execute(
                "SELECT * FROM experiments WHERE experiment_id = ?", (experiment_id,)
            ).fetchone()
            if row is None:
                return None
            return {**dict(row), "manifest": json.loads(row["payload_json"])}

    def list_experiments(self, *, market_id: str | None = None,
                         limit: int = 100, offset: int = 0) -> list[dict[str, Any]]:
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 1000:
            raise ValueError("limit must be an integer from 1 to 1000")
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            raise ValueError("offset must be a non-negative integer")
        with self._lock:
            if market_id is None:
                rows = self._connection.execute(
                    "SELECT experiment_id, market_id, created_at, payload_sha256 "
                    "FROM experiments ORDER BY created_at DESC, experiment_id LIMIT ? OFFSET ?",
                    (limit, offset),
                ).fetchall()
            else:
                rows = self._connection.execute(
                    "SELECT experiment_id, market_id, created_at, payload_sha256 "
                    "FROM experiments WHERE market_id = ? "
                    "ORDER BY created_at DESC, experiment_id LIMIT ? OFFSET ?",
                    (market_id, limit, offset),
                ).fetchall()
            return [dict(row) for row in rows]

    def list_fold_results(self, experiment_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._connection.execute(
                "SELECT * FROM fold_results WHERE experiment_id = ? ORDER BY evaluated_at, fold_id",
                (experiment_id,),
            ).fetchall()
            return [{**dict(row), "result": json.loads(row["payload_json"])} for row in rows]

    def list_decisions(self, experiment_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._connection.execute(
                "SELECT * FROM promotion_decisions WHERE experiment_id = ? "
                "ORDER BY decided_at, event_id", (experiment_id,),
            ).fetchall()
            return [{**dict(row), "decision": json.loads(row["payload_json"])} for row in rows]
