"""Append-only, evidence-backed fixture ingestion run events.

This store is an offline persistence primitive. It does not start workers, call
providers, infer provider health, or make records research-eligible.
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

_EVENT_TYPES = frozenset({"started", "progress", "completed", "partial", "failed", "cancelled"})
_TERMINAL_TYPES = frozenset({"completed", "partial", "failed", "cancelled"})
_COUNTER_FIELDS = ("records_received", "records_parsed", "records_accepted", "records_rejected", "records_quarantined")


def _utc(value: datetime) -> datetime:
    if not isinstance(value, datetime):
        raise TypeError("timestamp must be a datetime")
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timestamp must be timezone-aware")
    return value.astimezone(timezone.utc)


def _activity_freshness(event_type: str, occurred_at_utc: str, *, now_utc: datetime,
                        freshness_threshold_seconds: int) -> dict[str, object]:
    if isinstance(freshness_threshold_seconds, bool) or not isinstance(
        freshness_threshold_seconds, int
    ) or freshness_threshold_seconds <= 0:
        raise ValueError("freshness_threshold_seconds must be a positive integer")
    observed = datetime.fromisoformat(occurred_at_utc.replace("Z", "+00:00"))
    evaluated_at = _utc(now_utc)
    age_seconds = (evaluated_at - observed).total_seconds()
    if event_type in _TERMINAL_TYPES:
        state = "terminal"
    elif age_seconds < 0:
        state = "clock_skew"
    elif age_seconds > freshness_threshold_seconds:
        state = "stale"
    else:
        state = "fresh"
    return {
        "activity_age_seconds": age_seconds,
        "activity_freshness": state,
        "freshness_threshold_seconds": freshness_threshold_seconds,
        "evaluated_at_utc": evaluated_at.isoformat().replace("+00:00", "Z"),
    }


def _json(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _fingerprint(payload: Mapping[str, object]) -> str:
    return hashlib.sha256(_json(payload).encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class IngestionRunEvent:
    """One immutable event in a provider/sport-scoped ingestion run."""
    event_id: str
    run_id: str
    event_type: str
    source: str
    scope: Mapping[str, str]
    occurred_at_utc: datetime
    records_received: int = 0
    records_parsed: int = 0
    records_accepted: int = 0
    records_rejected: int = 0
    records_quarantined: int = 0
    source_reference: str | None = None
    payload_sha256: str | None = None
    error_code: str | None = None

    def __post_init__(self) -> None:
        for field in ("event_id", "run_id", "source"):
            value = getattr(self, field)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{field} must be a non-empty string")
        if not isinstance(self.event_type, str) or self.event_type not in _EVENT_TYPES:
            raise ValueError("unsupported ingestion event_type")
        if not isinstance(self.scope, Mapping) or not self.scope:
            raise ValueError("scope must be a non-empty mapping")
        if any(not isinstance(k, str) or not k.strip() or not isinstance(v, str) or not v.strip()
               for k, v in self.scope.items()):
            raise ValueError("scope keys and values must be non-empty strings")
        if "sport_id" not in self.scope:
            raise ValueError("scope must include sport_id")
        _utc(self.occurred_at_utc)
        counters = {}
        for field in _COUNTER_FIELDS:
            value = getattr(self, field)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"{field} must be a non-negative integer")
            counters[field] = value
        if counters["records_parsed"] > counters["records_received"]:
            raise ValueError("parsed records cannot exceed received records")
        if sum(counters[f] for f in ("records_accepted", "records_rejected", "records_quarantined")) > counters["records_parsed"]:
            raise ValueError("accepted, rejected and quarantined cannot exceed parsed records")
        if self.event_type == "started" and any(counters.values()):
            raise ValueError("started event counters must all be zero")
        for field in ("source_reference", "error_code"):
            value = getattr(self, field)
            if value is not None and (not isinstance(value, str) or not value.strip()):
                raise ValueError(f"{field} must be a non-empty string when supplied")
        if self.event_type == "failed" and not self.error_code:
            raise ValueError("failed ingestion event requires error_code")
        if self.payload_sha256 is not None:
            if not isinstance(self.payload_sha256, str) or len(self.payload_sha256) != 64 or any(
                ch not in "0123456789abcdefABCDEF" for ch in self.payload_sha256
            ):
                raise ValueError("payload_sha256 must be a 64-character hexadecimal digest")
            object.__setattr__(self, "payload_sha256", self.payload_sha256.lower())
        object.__setattr__(self, "scope", MappingProxyType(dict(self.scope)))


class IngestionEventStore:
    """SQLite event ledger with immutable rows and transactional run ordering."""
    def __init__(
        self, database: str | Path = ":memory:", *, read_only: bool = False,
    ) -> None:
        """Open the event ledger; read-only mode requires an existing file database.

        Read-only connections use SQLite URI mode=ro and skip journal changes and
        all schema DDL. Missing files are never created by an admin GET request.
        """
        self._read_only = read_only
        if read_only:
            if str(database) == ":memory:":
                raise ValueError("read-only mode requires an existing file-backed database")
            database_path = Path(database).expanduser().resolve()
            if not database_path.is_file():
                raise FileNotFoundError(f"ingestion event database does not exist: {database_path}")
            connection_target = database_path.as_uri() + "?mode=ro"
        else:
            connection_target = str(database)
        self._db = sqlite3.connect(
            connection_target, uri=read_only, check_same_thread=False,
            isolation_level=None,
        )
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys = ON")
        if not read_only and str(database) != ":memory:":
            self._db.execute("PRAGMA journal_mode = WAL")
        self._lock = threading.RLock()
        if not read_only:
            self._db.executescript("""
            CREATE TABLE IF NOT EXISTS ingestion_run_events (
                event_id TEXT PRIMARY KEY,
                run_id TEXT NOT NULL,
                sequence INTEGER NOT NULL CHECK(sequence > 0),
                event_type TEXT NOT NULL CHECK(event_type IN
                    ('started','progress','completed','partial','failed','cancelled')),
                source TEXT NOT NULL,
                scope_json TEXT NOT NULL,
                occurred_at_utc TEXT NOT NULL,
                records_received INTEGER NOT NULL CHECK(records_received >= 0),
                records_parsed INTEGER NOT NULL CHECK(records_parsed >= 0),
                records_accepted INTEGER NOT NULL CHECK(records_accepted >= 0),
                records_rejected INTEGER NOT NULL CHECK(records_rejected >= 0),
                records_quarantined INTEGER NOT NULL CHECK(records_quarantined >= 0),
                source_reference TEXT,
                payload_sha256 TEXT,
                error_code TEXT,
                event_fingerprint TEXT NOT NULL,
                UNIQUE(run_id, sequence),
                CHECK(records_parsed <= records_received),
                CHECK(records_accepted + records_rejected + records_quarantined <= records_parsed)
            );
            CREATE INDEX IF NOT EXISTS idx_ingestion_events_run_sequence
                ON ingestion_run_events(run_id, sequence);
            CREATE INDEX IF NOT EXISTS idx_ingestion_events_source_time
                ON ingestion_run_events(source, occurred_at_utc DESC);
            CREATE INDEX IF NOT EXISTS idx_ingestion_events_sport
                ON ingestion_run_events(json_extract(scope_json, '$.sport_id'));
            CREATE TRIGGER IF NOT EXISTS ingestion_events_no_update
                BEFORE UPDATE ON ingestion_run_events
                BEGIN SELECT RAISE(ABORT, 'ingestion run events are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS ingestion_events_no_delete
                BEFORE DELETE ON ingestion_run_events
                BEGIN SELECT RAISE(ABORT, 'ingestion run events are append-only'); END;
        """)

    @staticmethod
    def _payload(event: IngestionRunEvent) -> dict[str, object]:
        return {
            "event_id": event.event_id, "run_id": event.run_id,
            "event_type": event.event_type, "source": event.source,
            "scope": dict(event.scope),
            "occurred_at_utc": _utc(event.occurred_at_utc).isoformat().replace("+00:00", "Z"),
            **{field: getattr(event, field) for field in _COUNTER_FIELDS},
            "source_reference": event.source_reference,
            "payload_sha256": event.payload_sha256, "error_code": event.error_code,
        }

    def append(self, event: IngestionRunEvent) -> int:
        """Append an event; exact event-ID replay is idempotent, conflicts fail closed."""
        if not isinstance(event, IngestionRunEvent):
            raise TypeError("event must be an IngestionRunEvent")
        payload = self._payload(event)
        fingerprint = _fingerprint(payload)
        scope_json = _json(dict(event.scope))
        occurred = str(payload["occurred_at_utc"])
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                existing = self._db.execute(
                    "SELECT sequence, event_fingerprint FROM ingestion_run_events WHERE event_id=?",
                    (event.event_id,),
                ).fetchone()
                if existing:
                    if existing["event_fingerprint"] != fingerprint:
                        raise ValueError("event_id was replayed with conflicting evidence")
                    self._db.execute("COMMIT")
                    return int(existing["sequence"])
                previous = self._db.execute(
                    "SELECT * FROM ingestion_run_events WHERE run_id=? ORDER BY sequence DESC LIMIT 1",
                    (event.run_id,),
                ).fetchone()
                if previous is None:
                    if event.event_type != "started":
                        raise ValueError("first event for a run must be started")
                    sequence = 1
                else:
                    if previous["event_type"] in _TERMINAL_TYPES:
                        raise ValueError("cannot append events after a terminal run event")
                    if event.event_type == "started":
                        raise ValueError("run can contain only one started event")
                    if previous["source"] != event.source or previous["scope_json"] != scope_json:
                        raise ValueError("source and scope must remain constant within a run")
                    for field in _COUNTER_FIELDS:
                        if getattr(event, field) < previous[field]:
                            raise ValueError(f"{field} cannot decrease within a run")
                    sequence = int(previous["sequence"]) + 1
                self._db.execute(
                    """INSERT INTO ingestion_run_events (
                        event_id, run_id, sequence, event_type, source, scope_json,
                        occurred_at_utc, records_received, records_parsed, records_accepted,
                        records_rejected, records_quarantined, source_reference, payload_sha256,
                        error_code, event_fingerprint
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (event.event_id, event.run_id, sequence, event.event_type, event.source,
                     scope_json, occurred, *(getattr(event, f) for f in _COUNTER_FIELDS),
                     event.source_reference, event.payload_sha256, event.error_code, fingerprint),
                )
                self._db.execute("COMMIT")
                return sequence
            except Exception:
                self._db.execute("ROLLBACK")
                raise

    @staticmethod
    def _row(row: sqlite3.Row) -> dict[str, object]:
        return {
            "event_id": row["event_id"], "run_id": row["run_id"],
            "sequence": row["sequence"], "event_type": row["event_type"],
            "source": row["source"], "scope": json.loads(row["scope_json"]),
            "occurred_at_utc": row["occurred_at_utc"],
            **{field: row[field] for field in _COUNTER_FIELDS},
            "source_reference": row["source_reference"],
            "payload_sha256": row["payload_sha256"], "error_code": row["error_code"],
        }

    def get_run(self, run_id: str, *, freshness_threshold_seconds: int = 900,
                as_of_utc: datetime | None = None) -> dict[str, object] | None:
        if not isinstance(run_id, str) or not run_id.strip():
            raise ValueError("run_id must be a non-empty string")
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM ingestion_run_events WHERE run_id=? ORDER BY sequence", (run_id,)
            ).fetchall()
        if not rows:
            return None
        events = [self._row(row) for row in rows]
        previous_time = None
        for item in events:
            current_time = datetime.fromisoformat(str(item["occurred_at_utc"]).replace("Z", "+00:00"))
            item["timestamp_order_anomaly"] = previous_time is not None and current_time < previous_time
            previous_time = current_time
        latest = events[-1]
        freshness = _activity_freshness(
            str(latest["event_type"]), str(latest["occurred_at_utc"]),
            now_utc=as_of_utc or datetime.now(timezone.utc),
            freshness_threshold_seconds=freshness_threshold_seconds,
        )
        return {
            "run_id": run_id, "source": latest["source"], "scope": latest["scope"],
            "status": "running" if latest["event_type"] in {"started", "progress"} else latest["event_type"],
            "event_count": len(events), "latest_event_at_utc": latest["occurred_at_utc"],
            "timestamp_order_anomaly": any(bool(item["timestamp_order_anomaly"]) for item in events),
            "counters": {field: latest[field] for field in _COUNTER_FIELDS},
            **freshness,
            "events": events,
            "interpretation": "persisted_ingestion_events_not_worker_health_or_prediction_readiness",
        }

    def list_runs(self, *, sport_id: str | None = None, source: str | None = None,
                  limit: int = 100, offset: int = 0, freshness_threshold_seconds: int = 900,
                  as_of_utc: datetime | None = None) -> dict[str, object]:
        if sport_id is not None and (not isinstance(sport_id, str) or not sport_id.strip()):
            raise ValueError("sport_id must be a non-empty string when supplied")
        if source is not None and (not isinstance(source, str) or not source.strip()):
            raise ValueError("source must be a non-empty string when supplied")
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 500:
            raise ValueError("limit must be an integer from 1 to 500")
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            raise ValueError("offset must be a non-negative integer")
        if isinstance(freshness_threshold_seconds, bool) or not isinstance(freshness_threshold_seconds, int) or freshness_threshold_seconds <= 0:
            raise ValueError("freshness_threshold_seconds must be a positive integer")
        evaluated_at = _utc(as_of_utc or datetime.now(timezone.utc))
        clauses, params = [], []
        if sport_id is not None:
            clauses.append("json_extract(e.scope_json, '$.sport_id')=?")
            params.append(sport_id)
        if source is not None:
            clauses.append("e.source=?")
            params.append(source)
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        cte = ("WITH latest AS (SELECT run_id, MAX(sequence) AS sequence "
               "FROM ingestion_run_events GROUP BY run_id) "
               "SELECT e.* FROM latest JOIN ingestion_run_events e "
               "ON e.run_id=latest.run_id AND e.sequence=latest.sequence")
        count_sql = ("WITH latest AS (SELECT run_id, MAX(sequence) AS sequence "
                     "FROM ingestion_run_events GROUP BY run_id) "
                     "SELECT COUNT(*) FROM latest JOIN ingestion_run_events e "
                     "ON e.run_id=latest.run_id AND e.sequence=latest.sequence" + where)
        with self._lock:
            total = int(self._db.execute(count_sql, params).fetchone()[0])
            rows = self._db.execute(
                cte + where + " ORDER BY e.occurred_at_utc DESC, e.run_id LIMIT ? OFFSET ?",
                (*params, limit, offset),
            ).fetchall()
        items = []
        for row in rows:
            latest = self._row(row)
            event_type = latest["event_type"]
            freshness = _activity_freshness(
                str(event_type), str(latest["occurred_at_utc"]), now_utc=evaluated_at,
                freshness_threshold_seconds=freshness_threshold_seconds,
            )
            items.append({
                "run_id": latest["run_id"], "source": latest["source"],
                "scope": latest["scope"],
                "status": "running" if event_type in {"started", "progress"} else event_type,
                "latest_event_at_utc": latest["occurred_at_utc"],
                "event_count": latest["sequence"],
                "counters": {field: latest[field] for field in _COUNTER_FIELDS},
                **freshness,
                "source_reference": latest["source_reference"],
                "payload_sha256": latest["payload_sha256"], "error_code": latest["error_code"],
            })
        return {
            "items": items, "total": total, "returned": len(items), "limit": limit,
            "offset": offset, "next_offset": offset + len(items) if offset + len(items) < total else None,
            "summary_scope": "full_filtered_population",
            "evaluated_at_utc": evaluated_at.isoformat().replace("+00:00", "Z"),
            "freshness_threshold_seconds": freshness_threshold_seconds,
            "interpretation": "persisted_ingestion_events_not_worker_health_or_prediction_readiness",
        }

    def get_event(self, event_id: str) -> dict[str, object] | None:
        """Return a minimal payload-free projection for one exact ingestion event ID."""
        if not isinstance(event_id, str) or not event_id.strip() or len(event_id) > 256:
            raise ValueError("event_id must be a non-empty string of at most 256 characters")
        with self._lock:
            row = self._db.execute(
                """SELECT event_id, run_id, sequence, event_type, source, scope_json,
                          occurred_at_utc, records_received, records_parsed,
                          records_accepted, records_rejected, records_quarantined,
                          source_reference, payload_sha256, error_code
                   FROM ingestion_run_events WHERE event_id=?""",
                (event_id,),
            ).fetchone()
        if row is None:
            return None
        return {
            "event_id": row["event_id"], "run_id": row["run_id"],
            "sequence": row["sequence"], "event_type": row["event_type"],
            "source": row["source"], "scope": json.loads(row["scope_json"]),
            "occurred_at_utc": row["occurred_at_utc"],
            **{field: row[field] for field in _COUNTER_FIELDS},
            "source_reference": row["source_reference"],
            "payload_sha256": row["payload_sha256"], "error_code": row["error_code"],
        }

    def close(self) -> None:
        with self._lock:
            self._db.close()
