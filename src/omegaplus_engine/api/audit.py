"""Append-only SQLite audit ledger for forecast eligibility decisions."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import threading


def _utc(value: datetime) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("evaluated_at_utc must be timezone-aware")
    return value.astimezone(timezone.utc)


class ForecastRequestAuditLedger:
    """Persist immutable eligibility decisions; this ledger never stores predictions."""

    def __init__(self, database: str | Path = ":memory:") -> None:
        self._connection = sqlite3.connect(
            str(database), check_same_thread=False, isolation_level=None,
        )
        self._connection.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        self._connection.executescript("""
            CREATE TABLE IF NOT EXISTS forecast_request_audit (
                request_id TEXT PRIMARY KEY,
                match_id TEXT NOT NULL,
                market_id TEXT NOT NULL,
                eligible INTEGER NOT NULL CHECK(eligible IN (0, 1)),
                reason_code TEXT NOT NULL,
                evaluated_at_utc TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                record_fingerprint TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_forecast_request_audit_match
                ON forecast_request_audit(match_id, evaluated_at_utc);
            CREATE TRIGGER IF NOT EXISTS forecast_request_audit_no_update
                BEFORE UPDATE ON forecast_request_audit
                BEGIN SELECT RAISE(ABORT, 'forecast request audit records are immutable'); END;
            CREATE TRIGGER IF NOT EXISTS forecast_request_audit_no_delete
                BEFORE DELETE ON forecast_request_audit
                BEGIN SELECT RAISE(ABORT, 'forecast request audit records are immutable'); END;
        """)

    def close(self) -> None:
        with self._lock:
            self._connection.close()

    def record_decision(
        self,
        *,
        request_id: str,
        match_id: str,
        market_id: str,
        eligible: bool,
        reason_code: str,
        evaluated_at_utc: datetime,
    ) -> dict:
        for field, value in (
            ("request_id", request_id), ("match_id", match_id),
            ("market_id", market_id), ("reason_code", reason_code),
        ):
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{field} must be non-empty")
        if not isinstance(eligible, bool):
            raise ValueError("eligible must be an explicit boolean")
        evaluated = _utc(evaluated_at_utc)
        payload = {
            "request_id": request_id.strip(),
            "match_id": match_id.strip(),
            "market_id": market_id.strip(),
            "eligible": eligible,
            "reason_code": reason_code.strip(),
            "evaluated_at_utc": evaluated.isoformat().replace("+00:00", "Z"),
        }
        encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
        fingerprint = "sha256:" + hashlib.sha256(encoded.encode("utf-8")).hexdigest()
        with self._lock:
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                existing = self._connection.execute(
                    "SELECT payload_json, record_fingerprint FROM forecast_request_audit WHERE request_id = ?",
                    (payload["request_id"],),
                ).fetchone()
                if existing is not None:
                    if existing["payload_json"] != encoded:
                        raise ValueError("request_id already exists with a conflicting eligibility decision")
                    self._connection.execute("COMMIT")
                    return {
                        **payload,
                        "record_fingerprint": existing["record_fingerprint"],
                        "status": "existing_audit_record_reused",
                    }
                self._connection.execute(
                    "INSERT INTO forecast_request_audit VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        payload["request_id"], payload["match_id"], payload["market_id"],
                        int(eligible), payload["reason_code"], payload["evaluated_at_utc"],
                        encoded, fingerprint,
                    ),
                )
                self._connection.execute("COMMIT")
            except Exception:
                self._connection.execute("ROLLBACK")
                raise
        return {**payload, "record_fingerprint": fingerprint, "status": "audit_recorded"}

    def get(self, request_id: str) -> dict | None:
        with self._lock:
            row = self._connection.execute(
                "SELECT payload_json, record_fingerprint FROM forecast_request_audit WHERE request_id = ?",
                (request_id,),
            ).fetchone()
        if row is None:
            return None
        return {
            **json.loads(row["payload_json"]),
            "record_fingerprint": row["record_fingerprint"],
        }

    def list_for_match(self, match_id: str) -> list[dict]:
        with self._lock:
            rows = self._connection.execute(
                "SELECT payload_json, record_fingerprint FROM forecast_request_audit "
                "WHERE match_id = ? ORDER BY evaluated_at_utc, request_id",
                (match_id,),
            ).fetchall()
        return [
            {**json.loads(row["payload_json"]), "record_fingerprint": row["record_fingerprint"]}
            for row in rows
        ]
