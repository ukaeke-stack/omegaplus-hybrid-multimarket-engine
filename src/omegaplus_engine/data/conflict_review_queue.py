"""Append-only human review queue for cross-provider observation conflicts."""
from __future__ import annotations

from dataclasses import asdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import threading
from typing import Any

from omegaplus_engine.data.observation_reconciliation import ObservationConflict


STATUSES = {"pending", "investigating", "resolved", "escalated"}
TRANSITIONS = {
    "pending": {"investigating", "escalated"},
    "investigating": {"pending", "resolved", "escalated"},
    "escalated": {"investigating", "resolved"},
    "resolved": set(),
}


def _utc(value: datetime, name: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")
    return value.astimezone(timezone.utc)


def _stamp(value: datetime) -> str:
    return _utc(value, "timestamp").isoformat(timespec="microseconds").replace("+00:00", "Z")


def _snapshot(conflict: ObservationConflict) -> dict[str, Any]:
    if not isinstance(conflict, ObservationConflict):
        raise ValueError("conflict must be an ObservationConflict")
    if not conflict.canonical_match_id.strip() or conflict.entity_type not in {"fixture", "result"} or not conflict.field.strip():
        raise ValueError("conflict identity is invalid")
    values = []
    for item in conflict.values:
        if not item.source_id.strip() or not item.external_match_id.strip() or isinstance(item.observation_id, bool) or not isinstance(item.observation_id, int) or item.observation_id < 1:
            raise ValueError("conflict provenance is invalid")
        values.append({
            "source_id": item.source_id,
            "external_match_id": item.external_match_id,
            "observation_id": item.observation_id,
            "value": item.value,
        })
    if len(values) < 2:
        raise ValueError("a conflict requires at least two reported values")
    return {
        "canonical_match_id": conflict.canonical_match_id,
        "entity_type": conflict.entity_type,
        "field": conflict.field,
        "values": values,
    }


def _canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


class ConflictReviewQueue:
    """Persist conflict snapshots and append-only reviewer decisions.

    A finding remains blocking until a reviewer explicitly resolves it with
    attributable evidence. The queue does not decide provider authority.
    """

    def __init__(self, database: str | Path, *, timeout_seconds: float = 10.0) -> None:
        self.database = str(database)
        if isinstance(timeout_seconds, bool) or not isinstance(timeout_seconds, (int, float)) or timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")
        if self.database != ":memory:":
            Path(self.database).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._db = sqlite3.connect(self.database, timeout=float(timeout_seconds), isolation_level=None, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys = ON")
        if self.database != ":memory:":
            self._db.execute("PRAGMA journal_mode = WAL")
            self._db.execute("PRAGMA synchronous = FULL")
        self._db.executescript("""
            CREATE TABLE IF NOT EXISTS conflict_items (
                conflict_id TEXT PRIMARY KEY,
                fingerprint TEXT NOT NULL UNIQUE,
                snapshot_json TEXT NOT NULL,
                detected_at_utc TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS conflict_review_events (
                event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                conflict_id TEXT NOT NULL REFERENCES conflict_items(conflict_id),
                status TEXT NOT NULL CHECK (status IN ('pending','investigating','resolved','escalated')),
                reviewer TEXT,
                evidence_ref TEXT,
                rationale TEXT,
                occurred_at_utc TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_conflict_review_events
                ON conflict_review_events(conflict_id, event_id);
            CREATE TRIGGER IF NOT EXISTS conflict_items_no_update
                BEFORE UPDATE ON conflict_items
                BEGIN SELECT RAISE(ABORT, 'conflict snapshots are immutable'); END;
            CREATE TRIGGER IF NOT EXISTS conflict_items_no_delete
                BEFORE DELETE ON conflict_items
                BEGIN SELECT RAISE(ABORT, 'conflict snapshots are immutable'); END;
            CREATE TRIGGER IF NOT EXISTS conflict_review_events_no_update
                BEFORE UPDATE ON conflict_review_events
                BEGIN SELECT RAISE(ABORT, 'conflict review events are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS conflict_review_events_no_delete
                BEFORE DELETE ON conflict_review_events
                BEGIN SELECT RAISE(ABORT, 'conflict review events are append-only'); END;
        """)

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def __enter__(self) -> "ConflictReviewQueue":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def record(self, conflict: ObservationConflict, *, detected_at_utc: datetime) -> dict[str, Any]:
        snapshot = _snapshot(conflict)
        encoded = _canonical_json(snapshot)
        fingerprint = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
        detected = _stamp(_utc(detected_at_utc, "detected_at_utc"))
        conflict_id = fingerprint
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                self._db.execute(
                    "INSERT OR IGNORE INTO conflict_items(conflict_id,fingerprint,snapshot_json,detected_at_utc) VALUES(?,?,?,?)",
                    (conflict_id, fingerprint, encoded, detected),
                )
                row = self._db.execute("SELECT * FROM conflict_items WHERE fingerprint=?", (fingerprint,)).fetchone()
                if row["snapshot_json"] != encoded:
                    raise ValueError("conflict fingerprint collision")
                exists = self._db.execute(
                    "SELECT 1 FROM conflict_review_events WHERE conflict_id=? LIMIT 1", (conflict_id,)
                ).fetchone()
                if exists is None:
                    self._db.execute(
                        "INSERT INTO conflict_review_events(conflict_id,status,occurred_at_utc) VALUES(?,?,?)",
                        (conflict_id, "pending", detected),
                    )
                self._db.commit()
                return self.get(conflict_id)
            except Exception:
                self._db.rollback()
                raise

    def _current(self, conflict_id: str) -> sqlite3.Row:
        row = self._db.execute(
            "SELECT * FROM conflict_review_events WHERE conflict_id=? ORDER BY event_id DESC LIMIT 1",
            (conflict_id,),
        ).fetchone()
        if row is None:
            raise KeyError("conflict not found")
        return row

    def review(
        self, conflict_id: str, status: str, *, reviewer: str,
        evidence_ref: str, rationale: str,
        occurred_at_utc: datetime,
    ) -> dict[str, Any]:
        if status not in STATUSES - {"pending"}:
            raise ValueError("review status must be investigating, resolved, or escalated")
        for name, value in (("reviewer", reviewer), ("evidence_ref", evidence_ref), ("rationale", rationale)):
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be non-empty")
        occurred = _stamp(_utc(occurred_at_utc, "occurred_at_utc"))
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                current = self._current(conflict_id)
                if status not in TRANSITIONS[current["status"]]:
                    raise ValueError(f"invalid conflict review transition: {current['status']} -> {status}")
                self._db.execute(
                    """INSERT INTO conflict_review_events
                    (conflict_id,status,reviewer,evidence_ref,rationale,occurred_at_utc)
                    VALUES(?,?,?,?,?,?)""",
                    (conflict_id, status, reviewer.strip(), evidence_ref.strip(), rationale.strip(), occurred),
                )
                self._db.commit()
                return self.get(conflict_id)
            except Exception:
                self._db.rollback()
                raise

    def get(self, conflict_id: str) -> dict[str, Any]:
        with self._lock:
            item = self._db.execute("SELECT * FROM conflict_items WHERE conflict_id=?", (conflict_id,)).fetchone()
            if item is None:
                raise KeyError("conflict not found")
            current = self._current(conflict_id)
            return {
                "conflict_id": item["conflict_id"],
                "fingerprint": item["fingerprint"],
                "snapshot": json.loads(item["snapshot_json"]),
                "detected_at_utc": item["detected_at_utc"],
                "status": current["status"],
                "blocking": current["status"] != "resolved",
                "events": self.events(conflict_id),
            }

    def events(self, conflict_id: str) -> tuple[dict[str, Any], ...]:
        with self._lock:
            rows = self._db.execute(
                "SELECT status,reviewer,evidence_ref,rationale,occurred_at_utc FROM conflict_review_events WHERE conflict_id=? ORDER BY event_id",
                (conflict_id,),
            ).fetchall()
            if not rows:
                raise KeyError("conflict not found")
            return tuple(dict(row) for row in rows)

    def list_conflicts(self, *, blocking_only: bool = False) -> tuple[dict[str, Any], ...]:
        with self._lock:
            rows = self._db.execute("SELECT conflict_id FROM conflict_items ORDER BY detected_at_utc, conflict_id").fetchall()
            items = tuple(self.get(row["conflict_id"]) for row in rows)
            return tuple(item for item in items if item["blocking"]) if blocking_only else items
