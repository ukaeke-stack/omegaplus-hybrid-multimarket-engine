"""Append-only, evidence-backed operational incident event ledger.

This is a persistence primitive. It does not detect incidents, page responders,
infer system health, or create operational telemetry.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import threading
from types import MappingProxyType
from typing import Mapping

_EVENT_TYPES = frozenset({"opened", "acknowledged", "mitigated", "resolved", "reopened"})
_SEVERITIES = frozenset({"critical", "high", "medium", "low"})
_CATEGORIES = frozenset({
    "provider", "ingestion", "data_quality", "result_poll",
    "worker", "security", "infrastructure", "other",
})
_TRANSITIONS = {
    "open": {"acknowledged", "mitigated", "resolved"},
    "acknowledged": {"mitigated", "resolved"},
    "mitigated": {"acknowledged", "resolved"},
    "resolved": {"reopened"},
}
_RESULTING_STATUS = {
    "opened": "open",
    "acknowledged": "acknowledged",
    "mitigated": "mitigated",
    "resolved": "resolved",
    "reopened": "open",
}
_MAX_SUMMARY_LENGTH = 1000
_MAX_EVIDENCE_REFS = 20
_MAX_EVIDENCE_REF_LENGTH = 512
_MAX_IDENTITY_LENGTH = 256
_MAX_SCOPE_FIELDS = 20
_MAX_SCOPE_KEY_LENGTH = 64
_MAX_SCOPE_VALUE_LENGTH = 256
_MAX_SCOPE_JSON_LENGTH = 4096


def _utc(value: datetime) -> datetime:
    if not isinstance(value, datetime):
        raise TypeError("occurred_at_utc must be a datetime")
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("occurred_at_utc must be timezone-aware")
    return value.astimezone(timezone.utc)


def _json(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _fingerprint(payload: Mapping[str, object]) -> str:
    return hashlib.sha256(_json(payload).encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class IncidentEvent:
    """One immutable, actor-attributed incident lifecycle event."""

    event_id: str
    incident_id: str
    event_type: str
    severity: str
    category: str
    source: str
    scope: Mapping[str, str]
    actor: str
    summary: str
    occurred_at_utc: datetime
    evidence_refs: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        for field in ("event_id", "incident_id", "source", "actor"):
            value = getattr(self, field)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{field} must be a non-empty string")
            if len(value) > _MAX_IDENTITY_LENGTH:
                raise ValueError(f"{field} exceeds the 256-character limit")
            if any(ord(char) < 32 for char in value):
                raise ValueError(f"{field} contains unsupported control characters")
        if not isinstance(self.event_type, str) or self.event_type not in _EVENT_TYPES:
            raise ValueError("unsupported incident event_type")
        if not isinstance(self.severity, str) or self.severity not in _SEVERITIES:
            raise ValueError("unsupported incident severity")
        if not isinstance(self.category, str) or self.category not in _CATEGORIES:
            raise ValueError("unsupported incident category")
        if not isinstance(self.scope, Mapping) or not self.scope:
            raise ValueError("scope must be a non-empty mapping")
        if len(self.scope) > _MAX_SCOPE_FIELDS:
            raise ValueError("scope exceeds the 20-field limit")
        if any(
            not isinstance(key, str) or not key.strip()
            or len(key) > _MAX_SCOPE_KEY_LENGTH
            or not isinstance(value, str) or not value.strip()
            or len(value) > _MAX_SCOPE_VALUE_LENGTH
            or any(ord(char) < 32 for char in key + value)
            for key, value in self.scope.items()
        ):
            raise ValueError("scope keys/values must be bounded non-empty strings without control characters")
        if len(_json(dict(self.scope)).encode("utf-8")) > _MAX_SCOPE_JSON_LENGTH:
            raise ValueError("serialized scope exceeds the 4096-byte limit")
        if not isinstance(self.summary, str) or not self.summary.strip():
            raise ValueError("summary must be a non-empty string")
        if len(self.summary) > _MAX_SUMMARY_LENGTH:
            raise ValueError("summary exceeds the 1000-character limit")
        if any(ord(char) < 32 and char not in "\t" for char in self.summary):
            raise ValueError("summary contains unsupported control characters")
        occurred = _utc(self.occurred_at_utc)
        object.__setattr__(self, "occurred_at_utc", occurred)
        if not isinstance(self.evidence_refs, (tuple, list)):
            raise ValueError("evidence_refs must be a tuple or list")
        refs = tuple(self.evidence_refs)
        if len(refs) > _MAX_EVIDENCE_REFS:
            raise ValueError("too many evidence references")
        if any(
            not isinstance(ref, str) or not ref.strip()
            or len(ref) > _MAX_EVIDENCE_REF_LENGTH
            for ref in refs
        ):
            raise ValueError("evidence references must be non-empty strings of at most 512 characters")
        if any(any(ord(char) < 32 for char in ref) for ref in refs):
            raise ValueError("evidence references contain unsupported control characters")
        if len(refs) != len(set(refs)):
            raise ValueError("evidence references must be unique")
        if self.event_type in {"mitigated", "resolved", "reopened"} and not refs:
            raise ValueError(f"{self.event_type} event requires evidence_refs")
        object.__setattr__(self, "scope", MappingProxyType(dict(self.scope)))
        object.__setattr__(self, "evidence_refs", refs)


class IncidentEventStore:
    """SQLite incident ledger with append-only rows and transactional transitions."""

    def __init__(self, database: str | Path = ":memory:", *, read_only: bool = False) -> None:
        self._read_only = read_only
        if read_only:
            if str(database) == ":memory:":
                raise ValueError("read-only mode requires an existing file-backed database")
            path = Path(database).expanduser().resolve()
            if not path.is_file():
                raise FileNotFoundError(f"incident database does not exist: {path}")
            target = path.as_uri() + "?mode=ro"
        else:
            target = str(database)
        self._db = sqlite3.connect(
            target, uri=read_only, check_same_thread=False, isolation_level=None, timeout=5
        )
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys = ON")
        self._lock = threading.RLock()
        if not read_only:
            if str(database) != ":memory:":
                self._db.execute("PRAGMA journal_mode = WAL")
            self._db.executescript("""
                CREATE TABLE IF NOT EXISTS incident_events (
                    event_id TEXT PRIMARY KEY,
                    incident_id TEXT NOT NULL,
                    sequence INTEGER NOT NULL CHECK(sequence > 0),
                    event_type TEXT NOT NULL CHECK(event_type IN
                        ('opened','acknowledged','mitigated','resolved','reopened')),
                    resulting_status TEXT NOT NULL CHECK(resulting_status IN
                        ('open','acknowledged','mitigated','resolved')),
                    severity TEXT NOT NULL CHECK(severity IN
                        ('critical','high','medium','low')),
                    category TEXT NOT NULL CHECK(category IN
                        ('provider','ingestion','data_quality','result_poll',
                         'worker','security','infrastructure','other')),
                    source TEXT NOT NULL,
                    scope_json TEXT NOT NULL,
                    actor TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    occurred_at_utc TEXT NOT NULL,
                    evidence_refs_json TEXT NOT NULL,
                    event_fingerprint TEXT NOT NULL,
                    UNIQUE(incident_id, sequence)
                );
                CREATE INDEX IF NOT EXISTS idx_incident_events_latest
                    ON incident_events(incident_id, sequence DESC);
                CREATE INDEX IF NOT EXISTS idx_incident_events_status
                    ON incident_events(resulting_status, occurred_at_utc DESC);
                CREATE INDEX IF NOT EXISTS idx_incident_events_category_time
                    ON incident_events(category, occurred_at_utc DESC);
                CREATE TRIGGER IF NOT EXISTS incident_events_no_update
                    BEFORE UPDATE ON incident_events
                    BEGIN SELECT RAISE(ABORT, 'incident events are append-only'); END;
                CREATE TRIGGER IF NOT EXISTS incident_events_no_delete
                    BEFORE DELETE ON incident_events
                    BEGIN SELECT RAISE(ABORT, 'incident events are append-only'); END;
            """)

    def close(self) -> None:
        self._db.close()

    @staticmethod
    def _payload(event: IncidentEvent) -> dict[str, object]:
        return {
            "event_id": event.event_id,
            "incident_id": event.incident_id,
            "event_type": event.event_type,
            "severity": event.severity,
            "category": event.category,
            "source": event.source,
            "scope": dict(event.scope),
            "actor": event.actor,
            "summary": event.summary,
            "occurred_at_utc": _utc(event.occurred_at_utc).isoformat().replace("+00:00", "Z"),
            "evidence_refs": list(event.evidence_refs),
        }

    def append(self, event: IncidentEvent) -> int:
        """Append an event; exact event-ID replay is idempotent, conflicts fail closed."""
        if self._read_only:
            raise sqlite3.OperationalError("incident event store is read-only")
        if not isinstance(event, IncidentEvent):
            raise TypeError("event must be an IncidentEvent")
        payload = self._payload(event)
        fingerprint = _fingerprint(payload)
        scope_json = _json(dict(event.scope))
        refs_json = _json(list(event.evidence_refs))
        occurred = str(payload["occurred_at_utc"])
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                existing = self._db.execute(
                    "SELECT sequence, event_fingerprint FROM incident_events WHERE event_id=?",
                    (event.event_id,),
                ).fetchone()
                if existing:
                    if existing["event_fingerprint"] != fingerprint:
                        raise ValueError("event_id was replayed with conflicting evidence")
                    self._db.execute("COMMIT")
                    return int(existing["sequence"])
                previous = self._db.execute(
                    "SELECT * FROM incident_events WHERE incident_id=? ORDER BY sequence DESC LIMIT 1",
                    (event.incident_id,),
                ).fetchone()
                if previous is None:
                    if event.event_type != "opened":
                        raise ValueError("first event for an incident must be opened")
                    sequence = 1
                else:
                    allowed = _TRANSITIONS[str(previous["resulting_status"])]
                    if event.event_type not in allowed:
                        raise ValueError(
                            f"invalid incident transition from {previous['resulting_status']} "
                            f"using {event.event_type}"
                        )
                    if (
                        previous["source"] != event.source
                        or previous["scope_json"] != scope_json
                        or previous["category"] != event.category
                    ):
                        raise ValueError("source, scope and category must remain constant within an incident")
                    sequence = int(previous["sequence"]) + 1
                resulting_status = _RESULTING_STATUS[event.event_type]
                self._db.execute(
                    """INSERT INTO incident_events (
                        event_id, incident_id, sequence, event_type, resulting_status,
                        severity, category, source, scope_json, actor, summary,
                        occurred_at_utc, evidence_refs_json, event_fingerprint
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        event.event_id, event.incident_id, sequence, event.event_type,
                        resulting_status, event.severity, event.category, event.source,
                        scope_json, event.actor, event.summary, occurred, refs_json, fingerprint,
                    ),
                )
                self._db.execute("COMMIT")
                return sequence
            except Exception:
                self._db.execute("ROLLBACK")
                raise

    @staticmethod
    def _row(row: sqlite3.Row) -> dict[str, object]:
        return {
            "event_id": row["event_id"],
            "incident_id": row["incident_id"],
            "sequence": row["sequence"],
            "event_type": row["event_type"],
            "status": row["resulting_status"],
            "severity": row["severity"],
            "category": row["category"],
            "source": row["source"],
            "scope": json.loads(row["scope_json"]),
            "actor": row["actor"],
            "summary": row["summary"],
            "occurred_at_utc": row["occurred_at_utc"],
            "evidence_refs": json.loads(row["evidence_refs_json"]),
        }

    def get_incident(self, incident_id: str) -> dict[str, object] | None:
        if not isinstance(incident_id, str) or not incident_id.strip():
            raise ValueError("incident_id must be a non-empty string")
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM incident_events WHERE incident_id=? ORDER BY sequence",
                (incident_id,),
            ).fetchall()
        if not rows:
            return None
        events = [self._row(row) for row in rows]
        latest = events[-1]
        return {
            "incident_id": incident_id,
            "status": latest["status"],
            "severity": latest["severity"],
            "category": latest["category"],
            "source": latest["source"],
            "scope": latest["scope"],
            "event_count": len(events),
            "latest_event_at_utc": latest["occurred_at_utc"],
            "events": events,
        }

    def list_incidents(
        self, *, status: str | None = None, severity: str | None = None,
        category: str | None = None, source: str | None = None,
        limit: int = 50, offset: int = 0,
    ) -> dict[str, object]:
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 200:
            raise ValueError("limit must be an integer between 1 and 200")
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            raise ValueError("offset must be a non-negative integer")
        allowed = {
            "status": (status, {"open", "acknowledged", "mitigated", "resolved"}),
            "severity": (severity, _SEVERITIES),
            "category": (category, _CATEGORIES),
            "source": (source, None),
        }
        clauses, values = [], []
        for field, (value, choices) in allowed.items():
            if value is not None:
                if not isinstance(value, str) or not value.strip():
                    raise ValueError(f"{field} must be a non-empty string")
                if choices is not None and value not in choices:
                    raise ValueError(f"unsupported {field}")
                clauses.append(f"{field if field != 'status' else 'resulting_status'} = ?")
                values.append(value)
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        latest_where = " AND " + " AND ".join(clauses) if clauses else ""
        with self._lock:
            total = self._db.execute(
                "SELECT COUNT(*) FROM (SELECT incident_id FROM incident_events "
                "GROUP BY incident_id) AS all_incidents"
            ).fetchone()[0]
            matching = self._db.execute(
                """SELECT COUNT(*) FROM (
                    SELECT incident_id, ROW_NUMBER() OVER (
                        PARTITION BY incident_id ORDER BY sequence DESC
                    ) AS rn, resulting_status, severity, category, source
                    FROM incident_events
                ) AS latest WHERE rn=1""" + latest_where,
                values,
            ).fetchone()[0]
            rows = self._db.execute(
                """SELECT incident_id, resulting_status, severity, category, source,
                          scope_json, occurred_at_utc, event_type, actor, sequence
                   FROM (
                       SELECT *, ROW_NUMBER() OVER (
                           PARTITION BY incident_id ORDER BY sequence DESC
                       ) AS rn
                       FROM incident_events
                   ) AS latest
                   WHERE rn=1""" + latest_where +
                " ORDER BY occurred_at_utc DESC, incident_id LIMIT ? OFFSET ?",
                [*values, limit, offset],
            ).fetchall()
        items = [{
            "incident_id": row["incident_id"],
            "status": row["resulting_status"],
            "severity": row["severity"],
            "category": row["category"],
            "source": row["source"],
            "scope": json.loads(row["scope_json"]),
            "latest_event_at_utc": row["occurred_at_utc"],
            "latest_event_type": row["event_type"],
            "latest_actor": row["actor"],
            "event_count": row["sequence"],
        } for row in rows]
        return {
            "items": items,
            "total": matching,
            "total_unfiltered": total,
            "returned": len(items),
            "limit": limit,
            "offset": offset,
        }
