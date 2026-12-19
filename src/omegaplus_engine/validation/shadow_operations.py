"""Deterministic, operator-invoked shadow-run controls and monitoring.

This module does not schedule itself or fetch provider data. Callers must
supply a fixture and a forecast produced from already-authorized inputs.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import sqlite3
import threading
from typing import Any, Mapping

from omegaplus_engine.data.source_registry import DataSource, require_source_permission
from omegaplus_engine.validation.shadow_ledger import Over25ShadowLedger


TRANSIENT_HTTP = {408, 425, 429, 500, 502, 503, 504}


def classify_provider_error(error: BaseException) -> tuple[str, bool]:
    """Return a stable error code and whether bounded retry may be appropriate."""
    status = getattr(error, "status_code", None)
    if isinstance(error, TimeoutError):
        return "timeout", True
    if isinstance(status, int):
        if status == 429:
            return "rate_limited", True
        if status in TRANSIENT_HTTP:
            return "provider_unavailable", True
        if status in (401, 403):
            return "permission_denied", False
        if status in (400, 404, 422):
            return "invalid_request_or_payload", False
    if isinstance(error, PermissionError):
        return "permission_denied", False
    if isinstance(error, (ValueError, TypeError)):
        return "invalid_payload", False
    return "provider_error", False


def retry_delay_seconds(attempt: int, *, base_seconds: int = 2, cap_seconds: int = 300) -> int:
    """Compute deterministic capped exponential backoff; never sleeps or retries."""
    if isinstance(attempt, bool) or not isinstance(attempt, int) or attempt < 1:
        raise ValueError("attempt must be a positive integer")
    if base_seconds < 1 or cap_seconds < base_seconds:
        raise ValueError("invalid retry bounds")
    return min(cap_seconds, base_seconds * (2 ** min(attempt - 1, 30)))


class ShadowOperationsJournal:
    """Append-only operational events and alerts; SQLite is not WORM storage."""

    def __init__(self, database: str = ":memory:") -> None:
        self._db = sqlite3.connect(database, check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        self._db.executescript("""
            CREATE TABLE IF NOT EXISTS operation_events (
                event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                occurred_at_utc TEXT NOT NULL,
                run_id TEXT NOT NULL,
                event_type TEXT NOT NULL,
                status TEXT NOT NULL,
                error_code TEXT,
                retryable INTEGER NOT NULL,
                attempt INTEGER NOT NULL,
                details_json TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS operation_alerts (
                alert_id INTEGER PRIMARY KEY AUTOINCREMENT,
                occurred_at_utc TEXT NOT NULL,
                severity TEXT NOT NULL,
                alert_code TEXT NOT NULL,
                details_json TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS operation_event_keys (
                event_key TEXT PRIMARY KEY,
                event_id INTEGER NOT NULL UNIQUE REFERENCES operation_events(event_id)
            );
            CREATE TRIGGER IF NOT EXISTS operation_event_keys_no_update
              BEFORE UPDATE ON operation_event_keys BEGIN SELECT RAISE(ABORT, 'event keys are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS operation_event_keys_no_delete
              BEFORE DELETE ON operation_event_keys BEGIN SELECT RAISE(ABORT, 'event keys are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS operation_events_no_update
              BEFORE UPDATE ON operation_events BEGIN SELECT RAISE(ABORT, 'events are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS operation_events_no_delete
              BEFORE DELETE ON operation_events BEGIN SELECT RAISE(ABORT, 'events are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS operation_alerts_no_update
              BEFORE UPDATE ON operation_alerts BEGIN SELECT RAISE(ABORT, 'alerts are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS operation_alerts_no_delete
              BEFORE DELETE ON operation_alerts BEGIN SELECT RAISE(ABORT, 'alerts are append-only'); END;
        """)

    def record(self, *, occurred_at_utc: datetime, run_id: str, event_type: str,
               status: str, error_code: str | None = None, retryable: bool = False,
               attempt: int = 1, details: Mapping[str, Any] | None = None) -> int:
        if occurred_at_utc.tzinfo is None or occurred_at_utc.utcoffset() is None:
            raise ValueError("occurred_at_utc must be timezone-aware")
        if not run_id.strip() or not event_type.strip() or not status.strip():
            raise ValueError("run_id, event_type and status are required")
        if isinstance(attempt, bool) or not isinstance(attempt, int) or attempt < 1:
            raise ValueError("attempt must be a positive integer")
        payload = json.dumps(dict(details or {}), sort_keys=True, separators=(",", ":"), allow_nan=False)
        with self._lock:
            cursor = self._db.execute(
                """INSERT INTO operation_events
                   (occurred_at_utc,run_id,event_type,status,error_code,retryable,attempt,details_json)
                   VALUES (?,?,?,?,?,?,?,?)""",
                (occurred_at_utc.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
                 run_id, event_type, status, error_code, int(retryable), attempt, payload),
            )
            return int(cursor.lastrowid)

    def record_once(self, *, event_key: str, occurred_at_utc: datetime, run_id: str,
                    event_type: str, status: str, error_code: str | None = None,
                    retryable: bool = False, attempt: int = 1,
                    details: Mapping[str, Any] | None = None) -> int:
        """Append an operational event once; identical recovery calls are idempotent."""
        if not isinstance(event_key, str) or not event_key.strip():
            raise ValueError("event_key must be non-empty")
        if occurred_at_utc.tzinfo is None or occurred_at_utc.utcoffset() is None:
            raise ValueError("occurred_at_utc must be timezone-aware")
        if not run_id.strip() or not event_type.strip() or not status.strip():
            raise ValueError("run_id, event_type and status are required")
        if isinstance(attempt, bool) or not isinstance(attempt, int) or attempt < 1:
            raise ValueError("attempt must be a positive integer")
        payload = json.dumps(dict(details or {}), sort_keys=True, separators=(",", ":"), allow_nan=False)
        occurred = occurred_at_utc.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                existing = self._db.execute(
                    """SELECT e.event_id,e.occurred_at_utc,e.run_id,e.event_type,e.status,
                              e.error_code,e.retryable,e.attempt,e.details_json
                       FROM operation_event_keys k JOIN operation_events e USING(event_id)
                       WHERE k.event_key=?""", (event_key,)
                ).fetchone()
                expected = (occurred, run_id, event_type, status, error_code,
                            int(retryable), attempt, payload)
                if existing is not None:
                    actual = tuple(existing[key] for key in (
                        "occurred_at_utc", "run_id", "event_type", "status",
                        "error_code", "retryable", "attempt", "details_json"))
                    if actual != expected:
                        raise ValueError("event_key already exists with different event content")
                    self._db.execute("COMMIT")
                    return int(existing["event_id"])
                cursor = self._db.execute(
                    """INSERT INTO operation_events
                       (occurred_at_utc,run_id,event_type,status,error_code,retryable,attempt,details_json)
                       VALUES (?,?,?,?,?,?,?,?)""",
                    (occurred, run_id, event_type, status, error_code, int(retryable), attempt, payload),
                )
                event_id = int(cursor.lastrowid)
                self._db.execute("INSERT INTO operation_event_keys VALUES (?,?)", (event_key, event_id))
                self._db.execute("COMMIT")
                return event_id
            except Exception:
                if self._db.in_transaction:
                    self._db.execute("ROLLBACK")
                raise

    def alert(self, *, occurred_at_utc: datetime, severity: str,
              alert_code: str, details: Mapping[str, Any]) -> int:
        if occurred_at_utc.tzinfo is None or occurred_at_utc.utcoffset() is None:
            raise ValueError("occurred_at_utc must be timezone-aware")
        if severity not in {"info", "warning", "critical"} or not alert_code.strip():
            raise ValueError("invalid alert severity or code")
        payload = json.dumps(dict(details), sort_keys=True, separators=(",", ":"), allow_nan=False)
        with self._lock:
            cursor = self._db.execute(
                "INSERT INTO operation_alerts (occurred_at_utc,severity,alert_code,details_json) VALUES (?,?,?,?)",
                (occurred_at_utc.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
                 severity, alert_code, payload),
            )
            return int(cursor.lastrowid)

    def counts(self) -> dict[str, int]:
        with self._lock:
            events = self._db.execute(
                "SELECT status, COUNT(*) AS n FROM operation_events GROUP BY status"
            ).fetchall()
            alerts = self._db.execute("SELECT COUNT(*) FROM operation_alerts").fetchone()[0]
        return {"events": sum(row["n"] for row in events), "alerts": int(alerts),
                **{row["status"]: int(row["n"]) for row in events}}


def issue_shadow_forecast(
    ledger: Over25ShadowLedger,
    journal: ShadowOperationsJournal,
    *,
    run_id: str,
    source: DataSource,
    fixture_id: str,
    competition_id: str,
    kickoff_utc: datetime,
    issued_at_utc: datetime,
    data_observed_at_utc: datetime,
    maximum_data_age: timedelta,
    over25_probability: float,
    model_sha256: str,
    dataset_sha256: str,
    model_lifecycle: str,
    model_artifact_verified: bool,
    dataset_snapshot_verified: bool,
    attempt: int = 1,
) -> str:
    """Record one forecast only after fail-closed source, freshness and integrity checks.

    This is a shadow forecast, not production serving or a betting instruction.
    """
    if not isinstance(run_id, str) or not run_id.strip():
        raise ValueError("run_id must be non-empty")
    if isinstance(attempt, bool) or not isinstance(attempt, int) or attempt < 1:
        raise ValueError("attempt must be a positive integer")
    if issued_at_utc.tzinfo is None or issued_at_utc.utcoffset() is None:
        raise ValueError("issued_at_utc must be timezone-aware")
    try:
        require_source_permission(source, "acquisition")
        if model_lifecycle != "research_only":
            raise PermissionError("shadow runner accepts research_only artifacts only")
        if model_artifact_verified is not True or dataset_snapshot_verified is not True:
            raise ValueError("model artifact and persisted dataset snapshot must be verified")
        for name, value in (("issued_at_utc", issued_at_utc),
                            ("data_observed_at_utc", data_observed_at_utc)):
            if value.tzinfo is None or value.utcoffset() is None:
                raise ValueError(f"{name} must be timezone-aware")
        if not isinstance(maximum_data_age, timedelta) or maximum_data_age.total_seconds() < 0:
            raise ValueError("maximum_data_age must be a non-negative timedelta")
        age = issued_at_utc.astimezone(timezone.utc) - data_observed_at_utc.astimezone(timezone.utc)
        if age < timedelta(0) or age > maximum_data_age:
            raise ValueError("stale_data: source observation is future-dated or exceeds freshness limit")
        forecast_id = ledger.record_forecast(
            fixture_id=fixture_id, competition_id=competition_id, kickoff_utc=kickoff_utc,
            issued_at_utc=issued_at_utc, over25_probability=over25_probability,
            model_sha256=model_sha256, dataset_sha256=dataset_sha256,
        )
        journal.record(occurred_at_utc=issued_at_utc, run_id=run_id, event_type="forecast_recorded",
                       status="success", attempt=attempt,
                       details={"forecast_id": forecast_id, "fixture_id": fixture_id,
                                "source_id": source.source_id, "market": "over_2_5_goals"})
        return forecast_id
    except Exception as exc:
        code, retryable = classify_provider_error(exc)
        if isinstance(exc, ValueError) and "stale_data" in str(exc):
            code, retryable = "stale_data", False
        if isinstance(exc, ValueError) and "already has a shadow forecast" in str(exc):
            code, retryable = "duplicate_forecast", False
        journal.record(occurred_at_utc=issued_at_utc, run_id=run_id, event_type="forecast_rejected",
                       status="blocked", error_code=code, retryable=retryable, attempt=attempt,
                       details={"error": str(exc), "fixture_id": fixture_id,
                                "retry_delay_seconds": retry_delay_seconds(attempt) if retryable else None})
        raise


def evaluate_shadow_health(*, now_utc: datetime, last_success_at_utc: datetime | None,
                           pending_results: int, oldest_pending_since_utc: datetime | None,
                           maximum_success_gap: timedelta, maximum_settlement_lag: timedelta,
                           settled_sample_count: int, minimum_scoring_sample: int,
                           brier_score: float | None = None, log_loss: float | None = None,
                           brier_alert_threshold: float | None = None,
                           log_loss_alert_threshold: float | None = None) -> list[dict[str, Any]]:
    """Return alerts only; thresholds must be configured by the operator."""
    if now_utc.tzinfo is None or now_utc.utcoffset() is None:
        raise ValueError("now_utc must be timezone-aware")
    now = now_utc.astimezone(timezone.utc)
    if maximum_success_gap.total_seconds() < 0 or maximum_settlement_lag.total_seconds() < 0:
        raise ValueError("monitoring time thresholds must be non-negative")
    alerts: list[dict[str, Any]] = []
    if last_success_at_utc is None:
        alerts.append({"severity": "critical", "code": "no_successful_shadow_run"})
    else:
        if last_success_at_utc.tzinfo is None or last_success_at_utc.utcoffset() is None:
            raise ValueError("last_success_at_utc must be timezone-aware")
        last = last_success_at_utc.astimezone(timezone.utc)
        if now - last > maximum_success_gap:
            alerts.append({"severity": "warning", "code": "shadow_run_stale"})
    if pending_results < 0 or settled_sample_count < 0 or minimum_scoring_sample < 1:
        raise ValueError("counts must be non-negative and minimum_scoring_sample positive")
    if pending_results and oldest_pending_since_utc is not None:
        if oldest_pending_since_utc.tzinfo is None or oldest_pending_since_utc.utcoffset() is None:
            raise ValueError("oldest_pending_since_utc must be timezone-aware")
        oldest = oldest_pending_since_utc.astimezone(timezone.utc)
        if now - oldest > maximum_settlement_lag:
            alerts.append({"severity": "warning", "code": "results_pending_too_long",
                           "pending_results": pending_results})
    if settled_sample_count < minimum_scoring_sample:
        alerts.append({"severity": "info", "code": "insufficient_scoring_sample",
                       "settled_sample_count": settled_sample_count,
                       "minimum_scoring_sample": minimum_scoring_sample})
    if settled_sample_count >= minimum_scoring_sample:
        for metric, value, threshold in (("brier_score", brier_score, brier_alert_threshold),
                                         ("log_loss", log_loss, log_loss_alert_threshold)):
            if threshold is not None and value is not None and value > threshold:
                alerts.append({"severity": "warning", "code": metric + "_drift",
                               "observed": value, "threshold": threshold})
    return alerts
