"""Append-only audit ledger for completed-results ingestion runs."""
from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import threading


def _utc(value: str, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field} must be an ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


class ResultsIngestionRunLedger:
    """Persist immutable summaries; this ledger does not certify result truth."""

    _COUNTS = (
        "provider_fixtures_received",
        "completed_results_new",
        "completed_results_reused",
        "non_final_or_unsettled_skipped",
        "quality_findings",
    )

    def __init__(self, database: str | Path = ":memory:") -> None:
        self._db = sqlite3.connect(
            str(database), check_same_thread=False, isolation_level=None
        )
        self._db.row_factory = sqlite3.Row
        if str(database) != ":memory:":
            self._db.execute("PRAGMA journal_mode = WAL")
        self._lock = threading.RLock()
        self._db.executescript("""
            CREATE TABLE IF NOT EXISTS results_ingestion_runs (
                run_id TEXT PRIMARY KEY,
                requested_date TEXT NOT NULL,
                timezone_name TEXT NOT NULL,
                started_at_utc TEXT NOT NULL,
                completed_at_utc TEXT NOT NULL,
                provider_fixtures_received INTEGER NOT NULL CHECK(provider_fixtures_received >= 0),
                completed_results_new INTEGER NOT NULL CHECK(completed_results_new >= 0),
                completed_results_reused INTEGER NOT NULL CHECK(completed_results_reused >= 0),
                non_final_or_unsettled_skipped INTEGER NOT NULL CHECK(non_final_or_unsettled_skipped >= 0),
                quality_findings INTEGER NOT NULL CHECK(quality_findings >= 0),
                quota_json TEXT NOT NULL,
                report_json TEXT NOT NULL
            );
            CREATE TRIGGER IF NOT EXISTS results_ingestion_runs_no_update
                BEFORE UPDATE ON results_ingestion_runs
                BEGIN SELECT RAISE(ABORT, 'results ingestion runs are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS results_ingestion_runs_no_delete
                BEFORE DELETE ON results_ingestion_runs
                BEGIN SELECT RAISE(ABORT, 'results ingestion runs are append-only'); END;
        """)

    def record(self, run: dict[str, object]) -> dict[str, str]:
        required = (
            "run_id", "requested_date", "timezone_name",
            "started_at_utc", "completed_at_utc", *self._COUNTS,
        )
        if not isinstance(run, dict) or any(key not in run for key in required):
            raise ValueError("run is missing required results-ingestion metadata")
        for key in ("run_id", "requested_date", "timezone_name"):
            if not isinstance(run[key], str) or not run[key].strip():
                raise ValueError(f"{key} must be a non-empty string")
        started = _utc(run["started_at_utc"], "started_at_utc")
        completed = _utc(run["completed_at_utc"], "completed_at_utc")
        if completed < started:
            raise ValueError("completed_at_utc cannot precede started_at_utc")
        counts = []
        for key in self._COUNTS:
            value = run[key]
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"{key} must be a non-negative integer")
            counts.append(value)
        quota, report = run.get("quota", {}), run.get("report", {})
        if not isinstance(quota, dict) or not isinstance(report, dict):
            raise ValueError("quota and report must be objects")
        values = (
            run["run_id"], run["requested_date"], run["timezone_name"],
            started, completed, *counts,
            json.dumps(quota, sort_keys=True, separators=(",", ":")),
            json.dumps(report, sort_keys=True, separators=(",", ":")),
        )
        with self._lock:
            self._db.execute(
                """INSERT INTO results_ingestion_runs
                (run_id,requested_date,timezone_name,started_at_utc,completed_at_utc,
                 provider_fixtures_received,completed_results_new,completed_results_reused,
                 non_final_or_unsettled_skipped,quality_findings,quota_json,report_json)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                values,
            )
        return {"run_id": run["run_id"], "status": "recorded"}

    def recent(self, *, limit: int = 100) -> list[dict[str, object]]:
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
            raise ValueError("limit must be a positive integer")
        with self._lock:
            rows = self._db.execute(
                """SELECT * FROM results_ingestion_runs
                   ORDER BY completed_at_utc DESC, run_id DESC LIMIT ?""",
                (limit,),
            ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["quota"] = json.loads(item.pop("quota_json"))
            item["report"] = json.loads(item.pop("report_json"))
            result.append(item)
        return result

    def close(self) -> None:
        with self._lock:
            self._db.close()
