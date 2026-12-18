"""Append-only persistence and human acknowledgement for operational alerts."""
from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path


class EvidenceRetryAlertLedger:
    """Persist alert lifecycle events without changing provider or retry authority."""

    def __init__(self, database_path: str | Path) -> None:
        self.path = str(database_path)
        if self.path == ":memory:":
            raise ValueError("durable file-backed SQLite storage is required")
        with closing(self._connect()) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS evidence_retry_alert_evaluation_watermark (
                    singleton_id INTEGER PRIMARY KEY CHECK(singleton_id=1),
                    latest_snapshot_at_utc TEXT NOT NULL,
                    latest_recorded_at_utc TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS evidence_retry_alert_events (
                    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    alert_key TEXT NOT NULL,
                    provider_id TEXT NOT NULL,
                    evidence_kind TEXT NOT NULL,
                    alert_code TEXT NOT NULL,
                    severity TEXT NOT NULL,
                    state TEXT NOT NULL,
                    details_json TEXT NOT NULL,
                    recorded_at_utc TEXT NOT NULL,
                    CHECK(length(alert_key)=64),
                    CHECK(evidence_kind IN ('api_documentation','terms')),
                    CHECK(severity IN ('warning','critical')),
                    CHECK(state IN ('active','resolved'))
                );
                CREATE INDEX IF NOT EXISTS idx_retry_alert_latest
                    ON evidence_retry_alert_events(alert_key,event_id);
                CREATE TRIGGER IF NOT EXISTS retry_alert_events_no_update
                BEFORE UPDATE ON evidence_retry_alert_events
                BEGIN SELECT RAISE(ABORT, 'alert event history is append-only'); END;
                CREATE TRIGGER IF NOT EXISTS retry_alert_events_no_delete
                BEFORE DELETE ON evidence_retry_alert_events
                BEGIN SELECT RAISE(ABORT, 'alert event history is append-only'); END;
                CREATE TABLE IF NOT EXISTS evidence_retry_alert_acknowledgements (
                    acknowledgement_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    alert_key TEXT NOT NULL,
                    reviewer_id TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    evidence_reference TEXT NOT NULL,
                    acknowledged_at_utc TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_retry_alert_ack_latest
                    ON evidence_retry_alert_acknowledgements(alert_key,acknowledgement_id);
                CREATE TRIGGER IF NOT EXISTS retry_alert_ack_no_update
                BEFORE UPDATE ON evidence_retry_alert_acknowledgements
                BEGIN SELECT RAISE(ABORT, 'alert acknowledgement history is append-only'); END;
                CREATE TRIGGER IF NOT EXISTS retry_alert_ack_no_delete
                BEFORE DELETE ON evidence_retry_alert_acknowledgements
                BEGIN SELECT RAISE(ABORT, 'alert acknowledgement history is append-only'); END;
                CREATE TABLE IF NOT EXISTS evidence_retry_alert_recovery_reviews (
                    recovery_review_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    alert_key TEXT NOT NULL,
                    active_event_id INTEGER NOT NULL,
                    reviewer_id TEXT NOT NULL,
                    decision TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    evidence_reference TEXT NOT NULL,
                    reviewed_at_utc TEXT NOT NULL,
                    CHECK(length(alert_key)=64),
                    CHECK(decision IN ('recovered','still_active','insufficient_evidence'))
                );
                CREATE INDEX IF NOT EXISTS idx_retry_alert_recovery_history
                    ON evidence_retry_alert_recovery_reviews(alert_key,recovery_review_id);
                CREATE TRIGGER IF NOT EXISTS retry_alert_recovery_no_update
                BEFORE UPDATE ON evidence_retry_alert_recovery_reviews
                BEGIN SELECT RAISE(ABORT, 'recovery review history is append-only'); END;
                CREATE TRIGGER IF NOT EXISTS retry_alert_recovery_no_delete
                BEFORE DELETE ON evidence_retry_alert_recovery_reviews
                BEGIN SELECT RAISE(ABORT, 'recovery review history is append-only'); END;
            """)

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA synchronous=FULL")
        return db

    @staticmethod
    def _utc(value: datetime) -> str:
        if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("timestamp must be timezone-aware")
        return value.astimezone(timezone.utc).isoformat()

    @staticmethod
    def _alert_key(alert: dict) -> str:
        identity = {
            "provider_id": alert["provider_id"],
            "evidence_kind": alert["evidence_kind"],
            "code": alert["code"],
        }
        return hashlib.sha256(
            json.dumps(identity, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()

    @staticmethod
    def _safe_details(alert: dict) -> dict:
        allowed = {"observed_seconds", "observed_count", "reason_code", "evidence_status"}
        details = {}
        for key in allowed:
            value = alert.get(key)
            if value is None:
                continue
            if key == "reason_code":
                if not isinstance(value, str) or len(value) > 80 or not all(
                    char.isalnum() or char in "_-" for char in value
                ):
                    value = "unclassified"
            elif key in {"observed_seconds", "observed_count"}:
                if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                    raise ValueError("alert observed values must be non-negative integers")
            elif key == "evidence_status":
                if value not in {"changed", "invalid", "invalid_future_timestamp",
                                 "stale", "unavailable", "not_checked"}:
                    raise ValueError("unsupported evidence status")
            details[key] = value
        return details

    def record_evaluation(
        self, evaluation: dict, *, recorded_at_utc: datetime,
        snapshot_generated_at_utc: datetime | None = None,
    ) -> dict:
        """Append transitions while rejecting snapshots older than the accepted watermark."""
        timestamp = self._utc(recorded_at_utc)
        snapshot_timestamp = self._utc(snapshot_generated_at_utc or recorded_at_utc)
        if snapshot_timestamp > timestamp:
            raise ValueError("snapshot timestamp cannot be later than evaluation timestamp")
        if not isinstance(evaluation, dict) or not isinstance(evaluation.get("alerts"), (tuple, list)):
            raise ValueError("evaluation must contain an alerts sequence")
        incoming = {}
        for alert in evaluation["alerts"]:
            if not isinstance(alert, dict):
                raise ValueError("alerts must be mappings")
            provider = alert.get("provider_id")
            kind = alert.get("evidence_kind")
            code = alert.get("code")
            severity = alert.get("severity")
            if not isinstance(provider, str) or not provider.strip() or len(provider) > 200:
                raise ValueError("alert provider_id is invalid")
            if kind not in {"api_documentation", "terms"}:
                raise ValueError("alert evidence_kind is invalid")
            if not isinstance(code, str) or not code or len(code) > 80 or not all(
                char.isalnum() or char in "_-" for char in code
            ):
                raise ValueError("alert code is invalid")
            if severity not in {"warning", "critical"}:
                raise ValueError("alert severity is invalid")
            key = self._alert_key(alert)
            if key in incoming:
                raise ValueError("evaluation contains duplicate alert identities")
            incoming[key] = {
                "provider_id": provider, "evidence_kind": kind, "code": code,
                "severity": severity, "details": self._safe_details(alert),
            }

        raised, updated, resolved = [], [], []
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            watermark = db.execute("""
                SELECT latest_snapshot_at_utc, latest_recorded_at_utc
                FROM evidence_retry_alert_evaluation_watermark WHERE singleton_id=1
            """).fetchone()
            if watermark and snapshot_timestamp < watermark["latest_snapshot_at_utc"]:
                db.rollback()
                raise ValueError("stale snapshot rejected: generated timestamp is older than the accepted watermark")
            if watermark and timestamp < watermark["latest_recorded_at_utc"]:
                db.rollback()
                raise ValueError("out-of-order evaluation timestamp rejected")
            latest_rows = db.execute("""
                SELECT e.* FROM evidence_retry_alert_events e
                WHERE e.event_id=(SELECT MAX(x.event_id)
                  FROM evidence_retry_alert_events x WHERE x.alert_key=e.alert_key)
            """).fetchall()
            latest = {row["alert_key"]: dict(row) for row in latest_rows}
            for key, item in incoming.items():
                previous = latest.get(key)
                details_json = json.dumps(item["details"], sort_keys=True, separators=(",", ":"))
                if previous and previous["state"] == "active":
                    if previous["severity"] == item["severity"] and previous["details_json"] == details_json:
                        continue
                    state = "active"
                    updated.append(key)
                else:
                    state = "active"
                    raised.append(key)
                db.execute("""
                    INSERT INTO evidence_retry_alert_events
                    (alert_key,provider_id,evidence_kind,alert_code,severity,state,details_json,recorded_at_utc)
                    VALUES(?,?,?,?,?,?,?,?)
                """, (key,item["provider_id"],item["evidence_kind"],item["code"],
                      item["severity"],state,details_json,timestamp))
            for key, previous in latest.items():
                if previous["state"] == "active" and key not in incoming:
                    db.execute("""
                        INSERT INTO evidence_retry_alert_events
                        (alert_key,provider_id,evidence_kind,alert_code,severity,state,details_json,recorded_at_utc)
                        VALUES(?,?,?,?,?,'resolved',?,?)
                    """, (key,previous["provider_id"],previous["evidence_kind"],
                          previous["alert_code"],previous["severity"],
                          previous["details_json"],timestamp))
                    resolved.append(key)
            db.execute("""
                INSERT INTO evidence_retry_alert_evaluation_watermark
                    (singleton_id,latest_snapshot_at_utc,latest_recorded_at_utc)
                VALUES(1,?,?)
                ON CONFLICT(singleton_id) DO UPDATE SET
                    latest_snapshot_at_utc=excluded.latest_snapshot_at_utc,
                    latest_recorded_at_utc=excluded.latest_recorded_at_utc
            """, (snapshot_timestamp, timestamp))
            db.commit()
        return {"raised": tuple(sorted(raised)), "updated": tuple(sorted(updated)),
                "resolved": tuple(sorted(resolved))}

    def acknowledge(
        self, alert_key: str, *, reviewer_id: str, reason: str,
        evidence_reference: str, acknowledged_at_utc: datetime,
    ) -> int:
        """Append a human acknowledgement; it does not resolve or suppress an alert."""
        timestamp = self._utc(acknowledged_at_utc)
        if not isinstance(alert_key, str) or len(alert_key) != 64 or any(
            char not in "0123456789abcdef" for char in alert_key
        ):
            raise ValueError("alert_key must be a lowercase SHA-256 digest")
        if not isinstance(reviewer_id, str) or not reviewer_id.strip() or len(reviewer_id) > 120:
            raise ValueError("human reviewer identity is required")
        if reviewer_id.strip().lower().startswith("automated"):
            raise ValueError("acknowledgement requires a human reviewer")
        if not isinstance(reason, str) or not reason.strip() or len(reason) > 1000:
            raise ValueError("acknowledgement reason is required")
        if not isinstance(evidence_reference, str) or not evidence_reference.strip() or len(evidence_reference) > 500:
            raise ValueError("evidence reference is required")
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            active = db.execute("""
                SELECT state FROM evidence_retry_alert_events
                WHERE alert_key=? ORDER BY event_id DESC LIMIT 1
            """, (alert_key,)).fetchone()
            if active is None or active["state"] != "active":
                raise ValueError("only an active alert can be acknowledged")
            cursor = db.execute("""
                INSERT INTO evidence_retry_alert_acknowledgements
                (alert_key,reviewer_id,reason,evidence_reference,acknowledged_at_utc)
                VALUES(?,?,?,?,?)
            """, (alert_key,reviewer_id.strip(),reason.strip(),
                  evidence_reference.strip(),timestamp))
            db.commit()
            return int(cursor.lastrowid)

    def record_recovery_review(
        self, alert_key: str, *, reviewer_id: str, decision: str, reason: str,
        evidence_reference: str, reviewed_at_utc: datetime,
    ) -> int:
        """Append a human recovery assessment; only a later evaluation resolves the alert."""
        timestamp = self._utc(reviewed_at_utc)
        if not isinstance(alert_key, str) or len(alert_key) != 64 or any(
            char not in "0123456789abcdef" for char in alert_key
        ):
            raise ValueError("alert_key must be a lowercase SHA-256 digest")
        if not isinstance(reviewer_id, str) or not reviewer_id.strip() or len(reviewer_id) > 120:
            raise ValueError("human reviewer identity is required")
        if reviewer_id.strip().lower().startswith("automated"):
            raise ValueError("recovery review requires a human reviewer")
        if decision not in {"recovered", "still_active", "insufficient_evidence"}:
            raise ValueError("unsupported recovery decision")
        if not isinstance(reason, str) or not reason.strip() or len(reason) > 1000:
            raise ValueError("recovery reason is required")
        if not isinstance(evidence_reference, str) or not evidence_reference.strip() or len(evidence_reference) > 500:
            raise ValueError("recovery evidence reference is required")
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            active = db.execute("""
                SELECT event_id FROM evidence_retry_alert_events
                WHERE alert_key=? ORDER BY event_id DESC LIMIT 1
            """, (alert_key,)).fetchone()
            if active is None:
                raise ValueError("unknown alert")
            state = db.execute(
                "SELECT state FROM evidence_retry_alert_events WHERE event_id=?",
                (active["event_id"],),
            ).fetchone()
            if state["state"] != "active":
                raise ValueError("only an active alert can receive a recovery review")
            cursor = db.execute("""
                INSERT INTO evidence_retry_alert_recovery_reviews
                (alert_key,active_event_id,reviewer_id,decision,reason,evidence_reference,reviewed_at_utc)
                VALUES(?,?,?,?,?,?,?)
            """, (alert_key, active["event_id"], reviewer_id.strip(), decision,
                  reason.strip(), evidence_reference.strip(), timestamp))
            db.commit()
            return int(cursor.lastrowid)

    def recovery_review_history(self, alert_key: str) -> tuple[dict, ...]:
        with closing(self._connect()) as db:
            rows = db.execute("""
                SELECT * FROM evidence_retry_alert_recovery_reviews
                WHERE alert_key=? ORDER BY recovery_review_id
            """, (alert_key,)).fetchall()
        return tuple({
            "recovery_review_id": row["recovery_review_id"],
            "alert_key": row["alert_key"],
            "active_event_id": row["active_event_id"],
            "reviewer_id": row["reviewer_id"],
            "decision": row["decision"],
            "reason": row["reason"],
            "evidence_reference": row["evidence_reference"],
            "reviewed_at_utc": row["reviewed_at_utc"],
        } for row in rows)

    def active_alerts(self) -> tuple[dict, ...]:
        with closing(self._connect()) as db:
            rows = db.execute("""
                SELECT e.* FROM evidence_retry_alert_events e
                WHERE e.event_id=(SELECT MAX(x.event_id)
                  FROM evidence_retry_alert_events x WHERE x.alert_key=e.alert_key)
                  AND e.state='active'
                ORDER BY e.severity DESC,e.provider_id,e.evidence_kind,e.alert_code
            """).fetchall()
            output = []
            for row in rows:
                ack = db.execute("""
                    SELECT reviewer_id,reason,evidence_reference,acknowledged_at_utc
                    FROM evidence_retry_alert_acknowledgements
                    WHERE alert_key=? ORDER BY acknowledgement_id DESC LIMIT 1
                """, (row["alert_key"],)).fetchone()
                output.append({
                    "alert_key": row["alert_key"], "provider_id": row["provider_id"],
                    "evidence_kind": row["evidence_kind"], "code": row["alert_code"],
                    "severity": row["severity"], "state": row["state"],
                    "details": json.loads(row["details_json"]),
                    "recorded_at_utc": row["recorded_at_utc"],
                    "acknowledgement": dict(ack) if ack else None,
                })
        return tuple(output)

    def event_history(self, alert_key: str) -> tuple[dict, ...]:
        with closing(self._connect()) as db:
            rows = db.execute("""
                SELECT * FROM evidence_retry_alert_events
                WHERE alert_key=? ORDER BY event_id
            """, (alert_key,)).fetchall()
        return tuple({
            "event_id": row["event_id"], "alert_key": row["alert_key"],
            "state": row["state"], "severity": row["severity"],
            "details": json.loads(row["details_json"]),
            "recorded_at_utc": row["recorded_at_utc"],
        } for row in rows)
