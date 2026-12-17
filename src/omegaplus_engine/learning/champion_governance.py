"""Research-only, append-only champion approval and rollback decision ledger.

This module records explicit operator attestations. It never changes a live
champion, activates forecasting, or deploys an artifact.
"""
from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timezone
import hashlib
import json
import re
import sqlite3

_SHA256 = re.compile(r"[0-9a-f]{64}")
_SCHEMA = "omegaplus-champion-governance-event-v1"


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def _timestamp(value):
    if not isinstance(value, str):
        raise ValueError("occurred_at_utc must be an ISO-8601 timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("occurred_at_utc must be an ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("occurred_at_utc must be timezone-aware")
    return parsed.astimezone(timezone.utc)


def _fingerprint(value, field):
    if not isinstance(value, str) or _SHA256.fullmatch(value) is None:
        raise ValueError(f"{field} must be a lowercase SHA-256 fingerprint")
    return value


def _verify_validation_report(report, model_fingerprint, evidence_fingerprint):
    if not isinstance(report, Mapping):
        raise ValueError("validation_report must be a report mapping")
    data = dict(report)
    report_fingerprint = _fingerprint(data.get("report_fingerprint"), "validation_report.report_fingerprint")
    payload = {k: v for k, v in data.items() if k not in {"report_id", "report_fingerprint"}}
    actual = hashlib.sha256(_canonical(payload).encode()).hexdigest()
    if actual != report_fingerprint:
        raise ValueError("validation report fingerprint mismatch")
    if data.get("report_id") != "retrainval_" + report_fingerprint[:24]:
        raise ValueError("validation report ID mismatch")
    if data.get("report_schema") != "omegaplus-retraining-validation-report-v1":
        raise ValueError("validation report schema is unsupported")
    if data.get("validation_passed") is not True:
        raise ValueError("champion approval requires a passing validation report")
    if data.get("candidate_model_fingerprint") != model_fingerprint:
        raise ValueError("approved model does not match validated candidate model")
    if data.get("evidence_fingerprint") != evidence_fingerprint:
        raise ValueError("approval evidence does not match validation report evidence")
    return report_fingerprint


def build_governance_event(event: Mapping) -> dict:
    """Validate and fingerprint a human-attested governance decision.

    The approval and authorization fields are caller-supplied attestations;
    this function does not authenticate the person or execute the decision.
    """
    if not isinstance(event, Mapping):
        raise ValueError("event must be a mapping")
    data = dict(event)
    common = {
        "schema", "event_id", "action", "model_fingerprint",
        "occurred_at_utc", "approver_id", "reason",
        "explicit_authorization_attested", "authorization_scope",
        "evidence_fingerprint",
    }
    if data.get("action") == "approve_champion":
        required = common | {"validation_report"}
    elif data.get("action") == "approve_rollback":
        required = common | {"current_champion_fingerprint", "rollback_target_fingerprint"}
    else:
        raise ValueError("action must be approve_champion or approve_rollback")
    if set(data) != required or data.get("schema") != _SCHEMA:
        raise ValueError("event does not match the exact registered schema")
    for field in ("event_id", "approver_id", "reason", "authorization_scope"):
        if not isinstance(data[field], str) or not data[field].strip():
            raise ValueError(f"{field} must be non-empty")
    if not isinstance(data["explicit_authorization_attested"], bool) or not data["explicit_authorization_attested"]:
        raise ValueError("explicit operator authorization must be attested")
    if len(data["reason"]) > 2000 or len(data["authorization_scope"]) > 500:
        raise ValueError("reason or authorization_scope exceeds its maximum length")
    _fingerprint(data["model_fingerprint"], "model_fingerprint")
    _fingerprint(data["evidence_fingerprint"], "evidence_fingerprint")
    occurred = _timestamp(data["occurred_at_utc"])
    if data["action"] == "approve_champion":
        report_fingerprint = _verify_validation_report(
            data["validation_report"], data["model_fingerprint"], data["evidence_fingerprint"]
        )
        data.pop("validation_report")
        data["validation_report_fingerprint"] = report_fingerprint
        if data["authorization_scope"] != "champion_selection_only":
            raise ValueError("champion approval scope must be champion_selection_only")
    else:
        _fingerprint(data["current_champion_fingerprint"], "current_champion_fingerprint")
        _fingerprint(data["rollback_target_fingerprint"], "rollback_target_fingerprint")
        if data["current_champion_fingerprint"] == data["rollback_target_fingerprint"]:
            raise ValueError("rollback target must differ from current champion")
        if data["model_fingerprint"] != data["rollback_target_fingerprint"]:
            raise ValueError("model_fingerprint must identify the rollback target")
        if data["authorization_scope"] != "rollback_only":
            raise ValueError("rollback approval scope must be rollback_only")
    payload = {**data, "occurred_at_utc": occurred.isoformat().replace("+00:00", "Z")}
    fingerprint = hashlib.sha256(_canonical(payload).encode()).hexdigest()
    return {**payload, "event_fingerprint": fingerprint}


class ChampionGovernanceRegistry:
    """Append-only hash-chained record of approval decisions; no activation API."""

    def __init__(self, database=":memory:"):
        self._db = sqlite3.connect(str(database), isolation_level=None, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("""CREATE TABLE IF NOT EXISTS champion_governance_events (
            sequence INTEGER PRIMARY KEY AUTOINCREMENT,
            event_id TEXT NOT NULL UNIQUE,
            event_fingerprint TEXT NOT NULL,
            previous_event_fingerprint TEXT,
            event_json TEXT NOT NULL)""")
        self._db.executescript("""
            CREATE TRIGGER IF NOT EXISTS champion_governance_no_update
            BEFORE UPDATE ON champion_governance_events
            BEGIN SELECT RAISE(ABORT, 'governance events are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS champion_governance_no_delete
            BEFORE DELETE ON champion_governance_events
            BEGIN SELECT RAISE(ABORT, 'governance events are append-only'); END;
        """)

    def close(self):
        self._db.close()

    def record(self, event: Mapping) -> str:
        data = dict(event)
        common = {
            "schema", "event_id", "action", "model_fingerprint",
            "occurred_at_utc", "approver_id", "reason",
            "explicit_authorization_attested", "authorization_scope",
            "evidence_fingerprint",
        }
        if data.get("action") == "approve_champion":
            expected = common | {"validation_report_fingerprint", "event_fingerprint"}
            if data.get("authorization_scope") != "champion_selection_only":
                raise ValueError("champion approval scope must be champion_selection_only")
            _fingerprint(data.get("validation_report_fingerprint"), "validation_report_fingerprint")
        elif data.get("action") == "approve_rollback":
            expected = common | {"current_champion_fingerprint", "rollback_target_fingerprint", "event_fingerprint"}
            _fingerprint(data.get("current_champion_fingerprint"), "current_champion_fingerprint")
            _fingerprint(data.get("rollback_target_fingerprint"), "rollback_target_fingerprint")
            if data.get("authorization_scope") != "rollback_only":
                raise ValueError("rollback approval scope must be rollback_only")
            if data.get("model_fingerprint") != data.get("rollback_target_fingerprint") or data.get("current_champion_fingerprint") == data.get("rollback_target_fingerprint"):
                raise ValueError("rollback target binding is invalid")
        else:
            raise ValueError("action must be approve_champion or approve_rollback")
        if set(data) != expected or data.get("schema") != _SCHEMA:
            raise ValueError("stored governance event does not match the exact schema")
        for field in ("event_id", "approver_id", "reason"):
            if not isinstance(data.get(field), str) or not data[field].strip():
                raise ValueError(f"{field} must be non-empty")
        if data.get("explicit_authorization_attested") is not True:
            raise ValueError("explicit operator authorization must be attested")
        _fingerprint(data.get("model_fingerprint"), "model_fingerprint")
        _fingerprint(data.get("evidence_fingerprint"), "evidence_fingerprint")
        occurred = _timestamp(data.get("occurred_at_utc"))
        normalized = {**data, "occurred_at_utc": occurred.isoformat().replace("+00:00", "Z")}
        payload = {k: v for k, v in normalized.items() if k != "event_fingerprint"}
        actual = hashlib.sha256(_canonical(payload).encode()).hexdigest()
        if data.get("event_fingerprint") != actual:
            raise ValueError("governance event fingerprint mismatch")
        encoded = _canonical(data)
        self._db.execute("BEGIN IMMEDIATE")
        try:
            existing = self._db.execute(
                "SELECT event_fingerprint, event_json FROM champion_governance_events WHERE event_id=?",
                (data["event_id"],),
            ).fetchone()
            if existing:
                if existing["event_fingerprint"] != data["event_fingerprint"] or existing["event_json"] != encoded:
                    raise ValueError("event ID collision")
                self._db.execute("COMMIT")
                return data["event_id"]
            last = self._db.execute(
                "SELECT event_fingerprint FROM champion_governance_events ORDER BY sequence DESC LIMIT 1"
            ).fetchone()
            previous = last["event_fingerprint"] if last else None
            self._db.execute(
                "INSERT INTO champion_governance_events "
                "(event_id, event_fingerprint, previous_event_fingerprint, event_json) VALUES (?, ?, ?, ?)",
                (data["event_id"], data["event_fingerprint"], previous, encoded),
            )
            self._db.execute("COMMIT")
            return data["event_id"]
        except Exception:
            self._db.execute("ROLLBACK")
            raise

    def records(self):
        rows = self._db.execute(
            "SELECT event_fingerprint, previous_event_fingerprint, event_json "
            "FROM champion_governance_events ORDER BY sequence"
        ).fetchall()
        result = []
        previous = None
        for row in rows:
            if row["previous_event_fingerprint"] != previous:
                raise ValueError("governance event chain is broken")
            event = json.loads(row["event_json"])
            # Recompute the event hash directly: champion reports are represented
            # by their verified fingerprint in the stored governance event.
            payload = {k: v for k, v in event.items() if k != "event_fingerprint"}
            actual = hashlib.sha256(_canonical(payload).encode()).hexdigest()
            if actual != row["event_fingerprint"]:
                raise ValueError("stored governance event fingerprint mismatch")
            result.append(event)
            previous = row["event_fingerprint"]
        return tuple(result)
