"""Durable worker-process heartbeat events and freshness read model.

Heartbeats are emitted by the supervised process itself. They are evidence of
recent process activity, not proof that its child work or providers are healthy.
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
from typing import Callable, Mapping
from uuid import uuid4

_HEARTBEAT_STATUSES = frozenset({"running", "stopping", "stopped"})
_CONFIGURATION_KEYS = frozenset({"results_enabled", "statistics_enabled"})


def _utc(value: datetime, field: str) -> datetime:
    if not isinstance(value, datetime):
        raise TypeError(f"{field} must be a datetime")
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc)


def _json(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


@dataclass(frozen=True, slots=True)
class WorkerHeartbeat:
    heartbeat_id: str
    worker_name: str
    instance_id: str
    sequence: int
    status: str
    observed_at_utc: datetime
    started_at_utc: datetime
    heartbeat_interval_seconds: int
    configuration: Mapping[str, bool]

    def __post_init__(self) -> None:
        for field in ("heartbeat_id", "worker_name", "instance_id"):
            value = getattr(self, field)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{field} must be a non-empty string")
        if isinstance(self.sequence, bool) or not isinstance(self.sequence, int) or self.sequence < 1:
            raise ValueError("sequence must be a positive integer")
        if not isinstance(self.status, str) or self.status not in _HEARTBEAT_STATUSES:
            raise ValueError("unsupported worker heartbeat status")
        if (
            isinstance(self.heartbeat_interval_seconds, bool)
            or not isinstance(self.heartbeat_interval_seconds, int)
            or self.heartbeat_interval_seconds < 1
        ):
            raise ValueError("heartbeat_interval_seconds must be a positive integer")
        observed = _utc(self.observed_at_utc, "observed_at_utc")
        started = _utc(self.started_at_utc, "started_at_utc")
        object.__setattr__(self, "observed_at_utc", observed)
        object.__setattr__(self, "started_at_utc", started)
        if not isinstance(self.configuration, Mapping):
            raise ValueError("configuration must be a mapping")
        config = dict(self.configuration)
        if set(config) - _CONFIGURATION_KEYS:
            raise ValueError("configuration contains unsupported keys")
        if any(not isinstance(key, str) or not isinstance(value, bool) for key, value in config.items()):
            raise ValueError("configuration values must be booleans")
        object.__setattr__(self, "configuration", MappingProxyType(config))


def _payload(item: WorkerHeartbeat) -> dict[str, object]:
    return {
        "heartbeat_id": item.heartbeat_id,
        "worker_name": item.worker_name,
        "instance_id": item.instance_id,
        "sequence": item.sequence,
        "status": item.status,
        "observed_at_utc": item.observed_at_utc.isoformat().replace("+00:00", "Z"),
        "started_at_utc": item.started_at_utc.isoformat().replace("+00:00", "Z"),
        "heartbeat_interval_seconds": item.heartbeat_interval_seconds,
        "configuration": dict(item.configuration),
    }


def _fingerprint(item: WorkerHeartbeat) -> str:
    return hashlib.sha256(_json(_payload(item)).encode("utf-8")).hexdigest()


class WorkerHeartbeatStore:
    """Append-only heartbeat event store; supports read-only admin access."""

    def __init__(self, database: str | Path, *, read_only: bool = False):
        self._read_only = read_only
        if read_only:
            if str(database) == ":memory:":
                raise ValueError("read-only mode requires an existing file-backed database")
            path = Path(database).expanduser().resolve()
            if not path.is_file():
                raise FileNotFoundError(f"worker heartbeat database does not exist: {path}")
            target = path.as_uri() + "?mode=ro"
        else:
            target = str(database)
        self._db = sqlite3.connect(
            target, uri=read_only, check_same_thread=False, isolation_level=None,
            timeout=10,
        )
        self._db.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        if not read_only:
            self._db.execute("PRAGMA journal_mode = WAL")
            self._db.execute("PRAGMA synchronous = FULL")
            self._db.executescript("""
                CREATE TABLE IF NOT EXISTS worker_heartbeat_events (
                    heartbeat_id TEXT PRIMARY KEY,
                    worker_name TEXT NOT NULL,
                    instance_id TEXT NOT NULL,
                    sequence INTEGER NOT NULL CHECK(sequence > 0),
                    status TEXT NOT NULL CHECK(status IN ('running','stopping','stopped')),
                    observed_at_utc TEXT NOT NULL,
                    started_at_utc TEXT NOT NULL,
                    heartbeat_interval_seconds INTEGER NOT NULL CHECK(heartbeat_interval_seconds > 0),
                    configuration_json TEXT NOT NULL,
                    event_fingerprint TEXT NOT NULL,
                    UNIQUE(instance_id, sequence)
                );
                CREATE INDEX IF NOT EXISTS idx_worker_heartbeat_latest
                    ON worker_heartbeat_events(worker_name, instance_id, sequence DESC);
                CREATE TRIGGER IF NOT EXISTS worker_heartbeat_no_update
                    BEFORE UPDATE ON worker_heartbeat_events
                    BEGIN SELECT RAISE(ABORT, 'worker heartbeat events are append-only'); END;
                CREATE TRIGGER IF NOT EXISTS worker_heartbeat_no_delete
                    BEFORE DELETE ON worker_heartbeat_events
                    BEGIN SELECT RAISE(ABORT, 'worker heartbeat events are append-only'); END;
            """)

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def append(self, item: WorkerHeartbeat) -> bool:
        if self._read_only:
            raise PermissionError("worker heartbeat store is read-only")
        if not isinstance(item, WorkerHeartbeat):
            raise TypeError("item must be a WorkerHeartbeat")
        payload = _payload(item)
        fingerprint = _fingerprint(item)
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                existing = self._db.execute(
                    "SELECT event_fingerprint FROM worker_heartbeat_events WHERE heartbeat_id=?",
                    (item.heartbeat_id,),
                ).fetchone()
                if existing:
                    if existing["event_fingerprint"] != fingerprint:
                        raise ValueError("heartbeat_id replayed with conflicting content")
                    self._db.execute("COMMIT")
                    return False
                duplicate_sequence = self._db.execute(
                    "SELECT event_fingerprint FROM worker_heartbeat_events WHERE instance_id=? AND sequence=?",
                    (item.instance_id, item.sequence),
                ).fetchone()
                if duplicate_sequence:
                    raise ValueError("worker instance sequence is already recorded")
                previous = self._db.execute(
                    "SELECT sequence, worker_name, started_at_utc, heartbeat_interval_seconds, configuration_json, status FROM worker_heartbeat_events "
                    "WHERE instance_id=? ORDER BY sequence DESC LIMIT 1",
                    (item.instance_id,),
                ).fetchone()
                if previous is None:
                    if item.sequence != 1 or item.status != "running":
                        raise ValueError("first worker heartbeat must be running sequence 1")
                else:
                    if item.sequence != int(previous["sequence"]) + 1:
                        raise ValueError("worker heartbeat sequence must increase by exactly one")
                    if item.worker_name != previous["worker_name"]:
                        raise ValueError("worker_name must remain constant within an instance")
                    if item.started_at_utc.isoformat().replace("+00:00", "Z") != previous["started_at_utc"]:
                        raise ValueError("started_at_utc must remain constant within an instance")
                    if item.heartbeat_interval_seconds != previous["heartbeat_interval_seconds"]:
                        raise ValueError("heartbeat interval must remain constant within an instance")
                    if _json(dict(item.configuration)) != previous["configuration_json"]:
                        raise ValueError("configuration must remain constant within an instance")
                    allowed_transitions = {
                        "running": {"running", "stopping", "stopped"},
                        "stopping": {"stopped"},
                        "stopped": set(),
                    }
                    if item.status not in allowed_transitions[previous["status"]]:
                        raise ValueError("invalid worker heartbeat lifecycle transition")
                self._db.execute(
                    """INSERT INTO worker_heartbeat_events (
                        heartbeat_id, worker_name, instance_id, sequence, status,
                        observed_at_utc, started_at_utc, heartbeat_interval_seconds,
                        configuration_json, event_fingerprint
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        item.heartbeat_id, item.worker_name, item.instance_id,
                        item.sequence, item.status, payload["observed_at_utc"],
                        payload["started_at_utc"], item.heartbeat_interval_seconds,
                        _json(dict(item.configuration)), fingerprint,
                    ),
                )
                self._db.execute("COMMIT")
                return True
            except Exception:
                self._db.execute("ROLLBACK")
                raise

    def snapshot(
        self, *, worker_name: str | None = None, limit: int = 100,
        offset: int = 0, freshness_threshold_seconds: int = 90,
        as_of_utc: datetime | None = None,
    ) -> dict[str, object]:
        if worker_name is not None and (
            not isinstance(worker_name, str) or not worker_name.strip()
        ):
            raise ValueError("worker_name must be a non-empty string when supplied")
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 200:
            raise ValueError("limit must be an integer from 1 to 200")
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            raise ValueError("offset must be a non-negative integer")
        if (
            isinstance(freshness_threshold_seconds, bool)
            or not isinstance(freshness_threshold_seconds, int)
            or freshness_threshold_seconds < 1
        ):
            raise ValueError("freshness_threshold_seconds must be a positive integer")
        now = _utc(as_of_utc or datetime.now(timezone.utc), "as_of_utc")
        where = " WHERE worker_name=?" if worker_name is not None else ""
        params = (worker_name,) if worker_name is not None else ()
        query = """
            WITH latest AS (
                SELECT instance_id, MAX(sequence) AS sequence
                FROM worker_heartbeat_events GROUP BY instance_id
            )
            SELECT h.*,
                (SELECT COUNT(*) FROM worker_heartbeat_events all_events
                 WHERE all_events.instance_id=h.instance_id) AS event_count,
                (SELECT prior.observed_at_utc FROM worker_heartbeat_events prior
                 WHERE prior.instance_id=h.instance_id AND prior.sequence=h.sequence-1) AS previous_observed_at_utc
            FROM latest
            JOIN worker_heartbeat_events h
              ON h.instance_id=latest.instance_id AND h.sequence=latest.sequence
        """
        with self._lock:
            total = int(self._db.execute(
                "WITH latest AS (SELECT instance_id, MAX(sequence) AS sequence "
                "FROM worker_heartbeat_events GROUP BY instance_id) "
                "SELECT COUNT(*) FROM latest JOIN worker_heartbeat_events h "
                "ON h.instance_id=latest.instance_id AND h.sequence=latest.sequence" + where,
                params,
            ).fetchone()[0])
            rows = self._db.execute(
                query + where + " ORDER BY h.worker_name, h.instance_id LIMIT ? OFFSET ?",
                (*params, limit, offset),
            ).fetchall()
        items = []
        freshness_counts: dict[str, int] = {}
        for row in rows:
            observed = _utc(datetime.fromisoformat(row["observed_at_utc"].replace("Z", "+00:00")), "observed_at_utc")
            age = (now - observed).total_seconds()
            if row["status"] != "running":
                freshness = "terminal"
            elif age < 0:
                freshness = "clock_skew"
            elif age > freshness_threshold_seconds:
                freshness = "stale"
            else:
                freshness = "fresh"
            previous = row["previous_observed_at_utc"]
            timestamp_order_anomaly = False
            if previous:
                previous_dt = _utc(datetime.fromisoformat(previous.replace("Z", "+00:00")), "previous_observed_at_utc")
                timestamp_order_anomaly = observed < previous_dt
            item = {
                "worker_name": row["worker_name"],
                "instance_id": row["instance_id"],
                "sequence": row["sequence"],
                "status": row["status"],
                "heartbeat_at_utc": observed.isoformat().replace("+00:00", "Z"),
                "heartbeat_age_seconds": int(age),
                "heartbeat_interval_seconds": row["heartbeat_interval_seconds"],
                "freshness_threshold_seconds": freshness_threshold_seconds,
                "freshness_state": freshness,
                "started_at_utc": row["started_at_utc"],
                "configuration": json.loads(row["configuration_json"]),
                "event_count": row["event_count"],
                "timestamp_order_anomaly": timestamp_order_anomaly,
            }
            items.append(item)
            freshness_counts[freshness] = freshness_counts.get(freshness, 0) + 1
        return {
            "total": total,
            "returned": len(items),
            "limit": limit,
            "offset": offset,
            "as_of_utc": now.isoformat().replace("+00:00", "Z"),
            "freshness_threshold_seconds": freshness_threshold_seconds,
            "freshness_counts_this_page": freshness_counts,
            "items": items,
            "interpretation": "worker_process_heartbeat_recency_not_child_task_completion_or_provider_health",
        }


class WorkerHeartbeatEmitter:
    """Emit process-level heartbeats on an independent background thread."""

    def __init__(
        self, store: WorkerHeartbeatStore, *, worker_name: str,
        heartbeat_interval_seconds: int = 30,
        configuration: Mapping[str, bool] | None = None,
        instance_id: str | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ):
        if not isinstance(store, WorkerHeartbeatStore):
            raise TypeError("store must be a WorkerHeartbeatStore")
        if not isinstance(worker_name, str) or not worker_name.strip():
            raise ValueError("worker_name must be a non-empty string")
        if (
            isinstance(heartbeat_interval_seconds, bool)
            or not isinstance(heartbeat_interval_seconds, int)
            or heartbeat_interval_seconds < 1
        ):
            raise ValueError("heartbeat_interval_seconds must be a positive integer")
        self.store = store
        self.worker_name = worker_name
        self.heartbeat_interval_seconds = heartbeat_interval_seconds
        self.configuration = dict(configuration or {})
        # Validate the configuration contract before the background thread starts.
        WorkerHeartbeat(
            heartbeat_id="validation", worker_name=worker_name,
            instance_id=instance_id or "validation-instance", sequence=1,
            status="running", observed_at_utc=clock(), started_at_utc=clock(),
            heartbeat_interval_seconds=heartbeat_interval_seconds,
            configuration=self.configuration,
        )
        self.instance_id = instance_id or uuid4().hex
        self.clock = clock
        self.started_at_utc = _utc(clock(), "clock")
        self._sequence = 0
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.last_error_code: str | None = None
        self._started = False
        self._stopped = False

    def _emit(self, status: str) -> None:
        with self._lock:
            self._sequence += 1
            item = WorkerHeartbeat(
                heartbeat_id=f"{self.instance_id}:{self._sequence}",
                worker_name=self.worker_name,
                instance_id=self.instance_id,
                sequence=self._sequence,
                status=status,
                observed_at_utc=self.clock(),
                started_at_utc=self.started_at_utc,
                heartbeat_interval_seconds=self.heartbeat_interval_seconds,
                configuration=self.configuration,
            )
            try:
                self.store.append(item)
                self.last_error_code = None
            except Exception as exc:
                self.last_error_code = type(exc).__name__
                self._sequence -= 1
                raise

    def _run(self) -> None:
        while not self._stop.wait(self.heartbeat_interval_seconds):
            try:
                self._emit("running")
            except Exception:
                # A failed heartbeat is not hidden: last_error_code remains
                # available to the supervisor, and the read model will age stale.
                continue

    def start(self) -> None:
        if self._started:
            raise RuntimeError("heartbeat emitter has already been started")
        self._emit("running")
        self._started = True
        self._thread = threading.Thread(
            target=self._run,
            name=f"omegaplus-heartbeat-{self.worker_name}",
            daemon=True,
        )
        self._thread.start()

    def stop(self, *, join_timeout_seconds: float = 10.0) -> None:
        if not self._started or self._stopped:
            return
        if self._thread is not None and self._thread.is_alive():
            try:
                self._emit("stopping")
            finally:
                self._stop.set()
                self._thread.join(timeout=join_timeout_seconds)
            if self._thread.is_alive():
                raise TimeoutError("worker heartbeat thread did not stop")
        self._emit("stopped")
        self._stopped = True
        self._thread = None
