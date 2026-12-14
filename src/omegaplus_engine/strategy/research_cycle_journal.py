"""Durable, append-only journal and lease primitives for research cycles.

This module persists checkpoints; it does not start a scheduler or execute work.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
import sqlite3
from pathlib import Path
from typing import Any, Mapping


def _utc(value: datetime, name: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")
    return value.astimezone(timezone.utc)


def _json(value: Any) -> str:
    try:
        return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise ValueError("journal payload must be finite JSON data") from exc


class ResearchCycleJournal:
    """SQLite-backed immutable manifests, round checkpoints, and worker leases."""

    def __init__(self, database: str | Path):
        self.database = str(database)
        if not self.database.strip() or self.database == ":memory:":
            raise ValueError("durable research-cycle journal requires a filesystem database path")
        Path(self.database).parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database, timeout=10, isolation_level=None)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 10000")
        return connection

    def _initialize(self) -> None:
        with self._connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS research_cycles (
                    cycle_id TEXT PRIMARY KEY,
                    manifest_json TEXT NOT NULL,
                    status TEXT NOT NULL CHECK(status IN ('pending','running','completed','stopped','failed')),
                    lease_owner TEXT,
                    lease_expires_utc TEXT,
                    stop_reason TEXT,
                    created_at_utc TEXT NOT NULL,
                    updated_at_utc TEXT NOT NULL
                );
                CREATE TRIGGER IF NOT EXISTS research_cycle_manifest_immutable
                BEFORE UPDATE OF manifest_json ON research_cycles
                BEGIN SELECT RAISE(ABORT, 'research-cycle manifests are immutable'); END;
            CREATE TABLE IF NOT EXISTS research_cycle_rounds (
                    cycle_id TEXT NOT NULL REFERENCES research_cycles(cycle_id),
                    round_index INTEGER NOT NULL CHECK(round_index > 0),
                    checkpoint_json TEXT NOT NULL,
                    checkpoint_sha256 TEXT NOT NULL,
                    completed_at_utc TEXT NOT NULL,
                    PRIMARY KEY(cycle_id, round_index)
                );
                CREATE TRIGGER IF NOT EXISTS research_cycle_rounds_no_update
                    BEFORE UPDATE ON research_cycle_rounds
                    BEGIN SELECT RAISE(ABORT, 'research-cycle checkpoints are append-only'); END;
                CREATE TRIGGER IF NOT EXISTS research_cycle_rounds_no_delete
                    BEFORE DELETE ON research_cycle_rounds
                    BEGIN SELECT RAISE(ABORT, 'research-cycle checkpoints are append-only'); END;
            """)

    def create_or_get_cycle(self, cycle_id: str, manifest: Mapping[str, Any], *, now_utc: datetime) -> dict:
        if not isinstance(cycle_id, str) or not cycle_id.strip():
            raise ValueError("cycle_id must be non-empty")
        timestamp = _utc(now_utc, "now_utc").isoformat()
        encoded = _json(dict(manifest))
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM research_cycles WHERE cycle_id=?", (cycle_id,)).fetchone()
            if row is None:
                db.execute(
                    "INSERT INTO research_cycles(cycle_id,manifest_json,status,created_at_utc,updated_at_utc) VALUES(?,?,'pending',?,?)",
                    (cycle_id, encoded, timestamp, timestamp),
                )
            elif row["manifest_json"] != encoded:
                raise ValueError("cycle manifest is immutable and differs from the stored manifest")
            db.commit()
        return self.get_cycle(cycle_id)

    def acquire_lease(self, cycle_id: str, owner_id: str, *, now_utc: datetime, lease_seconds: int = 300) -> dict:
        now = _utc(now_utc, "now_utc")
        if not isinstance(owner_id, str) or not owner_id.strip():
            raise ValueError("owner_id must be non-empty")
        if isinstance(lease_seconds, bool) or not isinstance(lease_seconds, int) or not 1 <= lease_seconds <= 3600:
            raise ValueError("lease_seconds must be an integer from 1 to 3600")
        expiry = (now + timedelta(seconds=lease_seconds)).isoformat()
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM research_cycles WHERE cycle_id=?", (cycle_id,)).fetchone()
            if row is None:
                raise KeyError(cycle_id)
            if row["status"] in ("completed", "stopped"):
                raise ValueError("terminal research cycle cannot acquire a lease")
            old_expiry = row["lease_expires_utc"]
            if row["lease_owner"] and old_expiry and datetime.fromisoformat(old_expiry) > now and row["lease_owner"] != owner_id:
                raise RuntimeError("research cycle lease is held by another worker")
            db.execute(
                "UPDATE research_cycles SET status='running',lease_owner=?,lease_expires_utc=?,updated_at_utc=? WHERE cycle_id=?",
                (owner_id, expiry, now.isoformat(), cycle_id),
            )
            db.commit()
        return self.get_cycle(cycle_id)

    def renew_lease(self, cycle_id: str, owner_id: str, *, now_utc: datetime, lease_seconds: int = 300) -> dict:
        """Extend an active lease without allowing an expired owner to revive it."""
        now = _utc(now_utc, "now_utc")
        if not isinstance(owner_id, str) or not owner_id.strip():
            raise ValueError("owner_id must be non-empty")
        if isinstance(lease_seconds, bool) or not isinstance(lease_seconds, int) or not 1 <= lease_seconds <= 3600:
            raise ValueError("lease_seconds must be an integer from 1 to 3600")
        expiry = (now + timedelta(seconds=lease_seconds)).isoformat()
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM research_cycles WHERE cycle_id=?", (cycle_id,)).fetchone()
            if row is None:
                raise KeyError(cycle_id)
            current_expiry = row["lease_expires_utc"]
            if (row["status"] != "running" or row["lease_owner"] != owner_id
                    or not current_expiry or datetime.fromisoformat(current_expiry) <= now):
                raise RuntimeError("an active, unexpired lease owned by this worker is required to renew")
            db.execute(
                "UPDATE research_cycles SET lease_expires_utc=?,updated_at_utc=? WHERE cycle_id=?",
                (expiry, now.isoformat(), cycle_id),
            )
            db.commit()
        return self.get_cycle(cycle_id)

    def append_round(self, cycle_id: str, round_index: int, checkpoint: Mapping[str, Any], *,
                     owner_id: str, now_utc: datetime) -> dict:
        now = _utc(now_utc, "now_utc")
        if isinstance(round_index, bool) or not isinstance(round_index, int) or round_index < 1:
            raise ValueError("round_index must be a positive integer")
        encoded = _json(dict(checkpoint))
        digest = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            cycle = db.execute("SELECT * FROM research_cycles WHERE cycle_id=?", (cycle_id,)).fetchone()
            if cycle is None:
                raise KeyError(cycle_id)
            if cycle["lease_owner"] != owner_id or not cycle["lease_expires_utc"] or datetime.fromisoformat(cycle["lease_expires_utc"]) <= now:
                raise RuntimeError("valid worker lease required to append a checkpoint")
            prior = db.execute(
                "SELECT * FROM research_cycle_rounds WHERE cycle_id=? AND round_index=?",
                (cycle_id, round_index),
            ).fetchone()
            if prior is not None:
                if prior["checkpoint_sha256"] != digest or prior["checkpoint_json"] != encoded:
                    raise ValueError("round checkpoint is append-only and cannot be changed")
                db.commit()
                return self.get_round(cycle_id, round_index)
            latest = db.execute(
                "SELECT COALESCE(MAX(round_index),0) AS n FROM research_cycle_rounds WHERE cycle_id=?",
                (cycle_id,),
            ).fetchone()["n"]
            if round_index != latest + 1:
                raise ValueError("round checkpoints must be appended sequentially")
            db.execute(
                "INSERT INTO research_cycle_rounds VALUES(?,?,?,?,?)",
                (cycle_id, round_index, encoded, digest, now.isoformat()),
            )
            db.execute("UPDATE research_cycles SET updated_at_utc=? WHERE cycle_id=?", (now.isoformat(), cycle_id))
            db.commit()
        return self.get_round(cycle_id, round_index)

    def finish(self, cycle_id: str, *, owner_id: str, status: str, stop_reason: str, now_utc: datetime) -> dict:
        now = _utc(now_utc, "now_utc")
        if status not in ("completed", "stopped", "failed"):
            raise ValueError("status must be completed, stopped, or failed")
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM research_cycles WHERE cycle_id=?", (cycle_id,)).fetchone()
            if row is None:
                raise KeyError(cycle_id)
            if (row["lease_owner"] != owner_id or not row["lease_expires_utc"]
                    or datetime.fromisoformat(row["lease_expires_utc"]) <= now):
                raise RuntimeError("an active lease is required to finish a research cycle")
            db.execute(
                "UPDATE research_cycles SET status=?,stop_reason=?,lease_owner=NULL,lease_expires_utc=NULL,updated_at_utc=? WHERE cycle_id=?",
                (status, stop_reason, now.isoformat(), cycle_id),
            )
            db.commit()
        return self.get_cycle(cycle_id)

    def release_lease(self, cycle_id: str, *, owner_id: str, now_utc: datetime) -> dict:
        now = _utc(now_utc, "now_utc")
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM research_cycles WHERE cycle_id=?", (cycle_id,)).fetchone()
            if row is None:
                raise KeyError(cycle_id)
            if (row["lease_owner"] != owner_id or not row["lease_expires_utc"]
                    or datetime.fromisoformat(row["lease_expires_utc"]) <= now):
                raise RuntimeError("an active lease is required to release a research cycle lease")
            db.execute(
                "UPDATE research_cycles SET status='pending',lease_owner=NULL,lease_expires_utc=NULL,updated_at_utc=? WHERE cycle_id=?",
                (now.isoformat(), cycle_id),
            )
            db.commit()
        return self.get_cycle(cycle_id)

    def get_cycle(self, cycle_id: str) -> dict:
        with self._connect() as db:
            row = db.execute("SELECT * FROM research_cycles WHERE cycle_id=?", (cycle_id,)).fetchone()
        if row is None:
            raise KeyError(cycle_id)
        result = dict(row)
        result["manifest"] = json.loads(result.pop("manifest_json"))
        return result

    def get_round(self, cycle_id: str, round_index: int) -> dict:
        with self._connect() as db:
            row = db.execute(
                "SELECT * FROM research_cycle_rounds WHERE cycle_id=? AND round_index=?",
                (cycle_id, round_index),
            ).fetchone()
        if row is None:
            raise KeyError((cycle_id, round_index))
        result = dict(row)
        encoded = result.pop("checkpoint_json")
        actual_digest = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
        if actual_digest != result["checkpoint_sha256"]:
            raise ValueError("stored research-cycle checkpoint failed SHA-256 integrity verification")
        result["checkpoint"] = json.loads(encoded)
        return result

    def list_rounds(self, cycle_id: str) -> list[dict]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT round_index FROM research_cycle_rounds WHERE cycle_id=? ORDER BY round_index",
                (cycle_id,),
            ).fetchall()
        return [self.get_round(cycle_id, row["round_index"]) for row in rows]
