"""Append-only, idempotency-guarded executor for approved research replays."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import threading
from typing import Any, Callable

from omegaplus_engine.strategy.approved_evidence import ApprovedEvidenceManifest
from omegaplus_engine.strategy.execution_gateway import (
    ResearchExecutionPermit,
    authorize_approved_research_execution,
)
from omegaplus_engine.strategy.registry import ExperimentRegistry


def _utc(value: datetime | None) -> str:
    stamp = value or datetime.now(timezone.utc)
    if stamp.tzinfo is None or stamp.utcoffset() is None:
        raise ValueError("timestamp must be timezone-aware")
    return stamp.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


@dataclass(frozen=True, slots=True)
class ResearchRunReceipt:
    run_id: str
    experiment_id: str
    permit_fingerprint: str
    status: str
    result_fingerprint: str | None


class ResearchExecutionLedger:
    """Durable append-only run ledger; one run key can be claimed only once."""

    def __init__(self, database: str | Path = ":memory:") -> None:
        self._db = sqlite3.connect(str(database), check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        self._db.executescript("""
            CREATE TABLE IF NOT EXISTS research_runs (
                run_id TEXT PRIMARY KEY,
                experiment_id TEXT NOT NULL,
                permit_fingerprint TEXT NOT NULL,
                run_key TEXT NOT NULL,
                status TEXT NOT NULL CHECK(status IN ('running','completed','failed')),
                started_at_utc TEXT NOT NULL,
                UNIQUE(experiment_id, permit_fingerprint, run_key)
            );
            CREATE TABLE IF NOT EXISTS research_run_events (
                event_id TEXT PRIMARY KEY,
                run_id TEXT NOT NULL REFERENCES research_runs(run_id),
                status TEXT NOT NULL CHECK(status IN ('started','completed','failed')),
                occurred_at_utc TEXT NOT NULL,
                payload_json TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS research_run_results (
                run_id TEXT PRIMARY KEY REFERENCES research_runs(run_id),
                result_json TEXT NOT NULL,
                result_fingerprint TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS research_run_reviews (
                review_id TEXT PRIMARY KEY,
                run_id TEXT NOT NULL UNIQUE REFERENCES research_runs(run_id),
                decision TEXT NOT NULL CHECK(decision = 'do_not_retry'),
                actor TEXT NOT NULL,
                reason TEXT NOT NULL,
                reviewed_at_utc TEXT NOT NULL
            );
            CREATE TRIGGER IF NOT EXISTS research_run_reviews_no_update BEFORE UPDATE ON research_run_reviews
                BEGIN SELECT RAISE(ABORT, 'research run reviews are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS research_run_reviews_no_delete BEFORE DELETE ON research_run_reviews
                BEGIN SELECT RAISE(ABORT, 'research run reviews are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS research_runs_no_delete BEFORE DELETE ON research_runs
                BEGIN SELECT RAISE(ABORT, 'research runs are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS research_run_events_no_update BEFORE UPDATE ON research_run_events
                BEGIN SELECT RAISE(ABORT, 'research run events are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS research_run_events_no_delete BEFORE DELETE ON research_run_events
                BEGIN SELECT RAISE(ABORT, 'research run events are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS research_run_results_no_update BEFORE UPDATE ON research_run_results
                BEGIN SELECT RAISE(ABORT, 'research run results are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS research_run_results_no_delete BEFORE DELETE ON research_run_results
                BEGIN SELECT RAISE(ABORT, 'research run results are append-only'); END;
        """)
        self._db.execute("""
            CREATE TRIGGER IF NOT EXISTS research_runs_no_identity_update
            BEFORE UPDATE OF run_id, experiment_id, permit_fingerprint, run_key, started_at_utc
            ON research_runs BEGIN SELECT RAISE(ABORT, 'research run identity is immutable'); END
        """)

    def close(self) -> None:
        with self._lock:
            self._db.close()

    @staticmethod
    def _event_id(run_id: str, status: str, occurred: str, payload: dict[str, Any]) -> str:
        raw = json.dumps({"run_id": run_id, "status": status, "occurred_at_utc": occurred,
                          "payload": payload}, sort_keys=True, separators=(",", ":"), allow_nan=False)
        return "run_event_" + hashlib.sha256(raw.encode()).hexdigest()[:24]

    def reserve(self, permit: ResearchExecutionPermit, run_key: str, *, started_at_utc: datetime | None = None) -> str:
        if not isinstance(permit, ResearchExecutionPermit):
            raise ValueError("permit must be a ResearchExecutionPermit")
        if not isinstance(run_key, str) or not run_key.strip():
            raise ValueError("run_key must be non-empty")
        started = _utc(started_at_utc)
        identity = {"experiment_id": permit.experiment_id, "permit_fingerprint": permit.permit_fingerprint,
                    "run_key": run_key.strip()}
        run_id = "research_run_" + hashlib.sha256(
            json.dumps(identity, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()[:24]
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                existing = self._db.execute(
                    "SELECT run_id FROM research_runs WHERE experiment_id=? AND permit_fingerprint=? AND run_key=?",
                    (permit.experiment_id, permit.permit_fingerprint, run_key.strip())
                ).fetchone()
                if existing:
                    raise ValueError("run_key has already been claimed; duplicate execution is blocked")
                self._db.execute(
                    "INSERT INTO research_runs VALUES (?, ?, ?, ?, 'running', ?)",
                    (run_id, permit.experiment_id, permit.permit_fingerprint, run_key.strip(), started)
                )
                payload = {"run_key": run_key.strip(), "scope": permit.scope}
                self._db.execute(
                    "INSERT INTO research_run_events VALUES (?, ?, 'started', ?, ?)",
                    (self._event_id(run_id, "started", started, payload), run_id, started,
                     json.dumps(payload, sort_keys=True, separators=(",", ":")))
                )
                self._db.execute("COMMIT")
                return run_id
            except Exception:
                self._db.execute("ROLLBACK")
                raise

    def finish(self, run_id: str, status: str, payload: dict[str, Any], *, occurred_at_utc: datetime | None = None) -> str | None:
        if status not in {"completed", "failed"}:
            raise ValueError("terminal status must be completed or failed")
        if not isinstance(payload, dict):
            raise ValueError("run payload must be a dictionary")
        encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
        occurred = _utc(occurred_at_utc)
        result_fingerprint = "sha256:" + hashlib.sha256(encoded.encode()).hexdigest() if status == "completed" else None
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                row = self._db.execute("SELECT status FROM research_runs WHERE run_id=?", (run_id,)).fetchone()
                if row is None:
                    raise KeyError(f"unknown run_id: {run_id}")
                if row["status"] != "running":
                    raise ValueError("research run already has a terminal event")
                self._db.execute("UPDATE research_runs SET status=? WHERE run_id=?", (status, run_id))
                if status == "completed":
                    self._db.execute("INSERT INTO research_run_results VALUES (?, ?, ?)",
                                     (run_id, encoded, result_fingerprint))
                self._db.execute(
                    "INSERT INTO research_run_events VALUES (?, ?, ?, ?, ?)",
                    (self._event_id(run_id, status, occurred, payload), run_id, status, occurred, encoded)
                )
                self._db.execute("COMMIT")
                return result_fingerprint
            except Exception:
                self._db.execute("ROLLBACK")
                raise

    def list_interrupted(self) -> list[dict[str, Any]]:
        """Return unresolved running records; listing never triggers execution."""
        with self._lock:
            rows = self._db.execute("""
                SELECT r.run_id FROM research_runs r
                LEFT JOIN research_run_reviews v ON v.run_id = r.run_id
                WHERE r.status = 'running' AND v.run_id IS NULL
                ORDER BY r.started_at_utc, r.run_id
            """).fetchall()
        return [self.get(row["run_id"]) for row in rows]

    def verify_result(self, run_id: str) -> dict[str, Any]:
        """Recompute a completed result's digest and report integrity without mutation."""
        record = self.get(run_id)
        if record["status"] != "completed" or record["result"] is None:
            return {"run_id": run_id, "valid": False, "reason": "completed result is missing"}
        encoded = json.dumps(record["result"], sort_keys=True, separators=(",", ":"), allow_nan=False)
        actual = "sha256:" + hashlib.sha256(encoded.encode()).hexdigest()
        return {"run_id": run_id, "valid": actual == record["result_fingerprint"],
                "expected_fingerprint": record["result_fingerprint"], "actual_fingerprint": actual}

    def record_review(self, run_id: str, *, actor: str, reason: str,
                      reviewed_at_utc: datetime | None = None) -> str:
        """Record an explicit no-retry decision; never asserts the runner did no work."""
        if not isinstance(actor, str) or not actor.strip():
            raise ValueError("review actor is required")
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError("review reason is required")
        reviewed = _utc(reviewed_at_utc)
        payload = {"run_id": run_id, "decision": "do_not_retry", "actor": actor.strip(),
                   "reason": reason.strip(), "reviewed_at_utc": reviewed}
        review_id = "run_review_" + hashlib.sha256(
            json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()[:24]
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                row = self._db.execute("SELECT status FROM research_runs WHERE run_id=?", (run_id,)).fetchone()
                if row is None:
                    raise KeyError(f"unknown run_id: {run_id}")
                if row["status"] != "running":
                    raise ValueError("only interrupted running records can be reviewed")
                self._db.execute(
                    "INSERT INTO research_run_reviews VALUES (?, ?, 'do_not_retry', ?, ?, ?)",
                    (review_id, run_id, actor.strip(), reason.strip(), reviewed),
                )
                self._db.execute("COMMIT")
                return review_id
            except Exception:
                self._db.execute("ROLLBACK")
                raise

    def list_runs(self) -> list[dict[str, Any]]:
        """Return a stable chronological snapshot of all persisted research runs."""
        with self._lock:
            rows = self._db.execute(
                "SELECT run_id FROM research_runs ORDER BY started_at_utc, run_id"
            ).fetchall()
        return [self.get(row["run_id"]) for row in rows]

    def monitoring_summary(self) -> dict[str, Any]:
        """Summarize one database-consistent ledger snapshot without side effects.

        The read transaction is necessary in addition to the process-local lock:
        another ledger instance or process can write through a separate SQLite
        connection while this method is collecting runs, reviews, and results.
        """
        with self._lock:
            self._db.execute("BEGIN")
            try:
                # Pin the SQLite snapshot before reading any related tables.
                self._db.execute("SELECT COUNT(*) FROM research_runs").fetchone()
                runs = self.list_runs()
                counts = {"running": 0, "completed": 0, "failed": 0}
                failures: dict[str, int] = {}
                integrity_failures: list[str] = []
                for run in runs:
                    status = run["status"]
                    counts[status] += 1
                    if status == "failed":
                        failure_type = "UnknownError"
                        for event in reversed(run["events"]):
                            if event["status"] == "failed":
                                failure_type = event["payload"].get("error_type", failure_type)
                                break
                        failures[failure_type] = failures.get(failure_type, 0) + 1
                    elif status == "completed":
                        if not self.verify_result(run["run_id"])["valid"]:
                            integrity_failures.append(run["run_id"])

                # A reviewed do_not_retry record remains historically running,
                # but is excluded from unresolved operational alerts.
                interrupted = [run["run_id"] for run in self.list_interrupted()]
                reviewed_count = self._db.execute(
                    "SELECT COUNT(*) AS total FROM research_run_reviews"
                ).fetchone()["total"]
                alerts: list[dict[str, str]] = []
                for run_id in interrupted:
                    alerts.append({"severity": "critical", "code": "interrupted_run", "run_id": run_id})
                for run in runs:
                    if run["status"] == "failed":
                        error_type = next(
                            (event["payload"].get("error_type", "UnknownError")
                             for event in reversed(run["events"]) if event["status"] == "failed"),
                            "UnknownError",
                        )
                        alerts.append({"severity": "warning", "code": "execution_failed",
                                       "run_id": run["run_id"], "error_type": error_type})
                for run_id in integrity_failures:
                    alerts.append({"severity": "critical", "code": "result_integrity_failure", "run_id": run_id})
                severity_order = {"critical": 0, "warning": 1}
                alerts.sort(key=lambda item: (severity_order[item["severity"]], item["code"], item["run_id"]))
                summary = {
                    "total_runs": len(runs),
                    "status_counts": counts,
                    "failed_by_error_type": dict(sorted(failures.items())),
                    "interrupted_run_ids": interrupted,
                    "reviewed_no_retry_count": reviewed_count,
                    "result_integrity_failure_run_ids": integrity_failures,
                    "alerts": alerts,
                    "healthy": not interrupted and not integrity_failures,
                }
                self._db.execute("COMMIT")
                return summary
            except Exception:
                self._db.execute("ROLLBACK")
                raise

    @staticmethod
    def _canonical_json(value: Any) -> str:
        return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)

    def export_audit_snapshot(self) -> dict[str, Any]:
        """Export one transactionally consistent snapshot for independent retention.

        A read transaction pins one SQLite snapshot across run, event, result,
        and review queries. Without it, a concurrent writer could create a run
        and its review between separate reads, yielding a mixed-time export.
        """
        with self._lock:
            self._db.execute("BEGIN")
            try:
                # Pin the SQLite read snapshot before any other connection can write.
                self._db.execute("SELECT COUNT(*) FROM research_runs").fetchone()
                runs = self.list_runs()
                reviews = self._db.execute(
                    """SELECT review_id, run_id, decision, actor, reason, reviewed_at_utc
                       FROM research_run_reviews ORDER BY reviewed_at_utc, review_id"""
                ).fetchall()
                snapshot = {
                    "schema_version": 1,
                    "runs": runs,
                    "reviews": [dict(row) for row in reviews],
                }
                self._db.execute("COMMIT")
            except Exception:
                self._db.execute("ROLLBACK")
                raise
        fingerprint = "sha256:" + hashlib.sha256(
            self._canonical_json(snapshot).encode("utf-8")
        ).hexdigest()
        return {"snapshot": snapshot, "fingerprint": fingerprint}

    @classmethod
    def verify_audit_snapshot(cls, exported: dict[str, Any]) -> dict[str, Any]:
        """Verify an exported snapshot; independent retention is required for tamper evidence."""
        if not isinstance(exported, dict) or set(exported) != {"snapshot", "fingerprint"}:
            return {"valid": False, "reason": "invalid snapshot envelope"}
        snapshot = exported.get("snapshot")
        fingerprint = exported.get("fingerprint")
        if not isinstance(snapshot, dict) or snapshot.get("schema_version") != 1:
            return {"valid": False, "reason": "unsupported snapshot schema"}
        if not isinstance(fingerprint, str) or not fingerprint.startswith("sha256:"):
            return {"valid": False, "reason": "invalid snapshot fingerprint"}
        try:
            actual = "sha256:" + hashlib.sha256(
                cls._canonical_json(snapshot).encode("utf-8")
            ).hexdigest()
        except (TypeError, ValueError):
            return {"valid": False, "reason": "snapshot is not canonical JSON data"}
        return {
            "valid": actual == fingerprint,
            "expected_fingerprint": fingerprint,
            "actual_fingerprint": actual,
        }

    def get(self, run_id: str) -> dict[str, Any]:
        with self._lock:
            run = self._db.execute("SELECT * FROM research_runs WHERE run_id=?", (run_id,)).fetchone()
            if run is None:
                raise KeyError(f"unknown run_id: {run_id}")
            events = self._db.execute(
                "SELECT event_id, status, occurred_at_utc, payload_json FROM research_run_events WHERE run_id=? ORDER BY rowid",
                (run_id,)
            ).fetchall()
            result = self._db.execute(
                "SELECT result_json, result_fingerprint FROM research_run_results WHERE run_id=?", (run_id,)
            ).fetchone()
        return {
            **dict(run),
            "events": [{ "event_id": e["event_id"], "status": e["status"],
                         "occurred_at_utc": e["occurred_at_utc"], "payload": json.loads(e["payload_json"])}
                       for e in events],
            "result": json.loads(result["result_json"]) if result else None,
            "result_fingerprint": result["result_fingerprint"] if result else None,
        }


def execute_approved_research_replay(
    registry: ExperimentRegistry,
    manifest: ApprovedEvidenceManifest,
    permit: ResearchExecutionPermit,
    ledger: ResearchExecutionLedger,
    runner: Callable[[], dict[str, Any]],
    *,
    run_key: str,
    started_at_utc: datetime | None = None,
    finished_at_utc: datetime | None = None,
) -> ResearchRunReceipt:
    """Revalidate approval, claim one run key, execute once, and persist its outcome."""
    if not callable(runner):
        raise ValueError("runner must be callable")
    current_permit = authorize_approved_research_execution(registry, manifest)
    if current_permit != permit:
        raise ValueError("execution permit is forged or no longer matches approved evidence")
    run_id = ledger.reserve(permit, run_key, started_at_utc=started_at_utc)
    try:
        result = runner()
        if not isinstance(result, dict):
            raise ValueError("research runner must return a dictionary")
        fingerprint = ledger.finish(run_id, "completed", result, occurred_at_utc=finished_at_utc)
        return ResearchRunReceipt(run_id, permit.experiment_id, permit.permit_fingerprint,
                                  "completed", fingerprint)
    except Exception as exc:
        # Persist a bounded error description; never include arbitrary exception state.
        ledger.finish(run_id, "failed", {"error_type": type(exc).__name__},
                      occurred_at_utc=finished_at_utc)
        raise

def review_interrupted_research_run(
    registry: ExperimentRegistry,
    manifest: ApprovedEvidenceManifest,
    permit: ResearchExecutionPermit,
    ledger: ResearchExecutionLedger,
    run_id: str,
    *,
    actor: str,
    reason: str,
    reviewed_at_utc: datetime | None = None,
) -> str:
    """Revalidate approval and append an explicit no-retry review for an interrupted run."""
    current_permit = authorize_approved_research_execution(registry, manifest)
    if current_permit != permit:
        raise ValueError("execution permit is forged or no longer matches approved evidence")
    record = ledger.get(run_id)
    if record["experiment_id"] != permit.experiment_id or record["permit_fingerprint"] != permit.permit_fingerprint:
        raise ValueError("interrupted run does not belong to the supplied approved permit")
    return ledger.record_review(run_id, actor=actor, reason=reason, reviewed_at_utc=reviewed_at_utc)
