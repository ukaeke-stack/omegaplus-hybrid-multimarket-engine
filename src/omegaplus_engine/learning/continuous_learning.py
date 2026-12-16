"""Evidence-gated continuous-learning trigger; never trains or promotes models.

The trigger compares two immutable, training-partition-only snapshots. It emits
an auditable retraining proposal when enough new eligible examples have arrived
and the configured retraining interval has elapsed. It does not access holdouts,
fit models, choose champions, or enable forecasting.
"""
from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import re
import sqlite3
from typing import Any

_SHA256 = re.compile(r"[0-9a-f]{64}")
_SNAPSHOT_SCHEMA = "omegaplus-training-snapshot-v1"
_PROPOSAL_SCHEMA = "omegaplus-retraining-proposal-v1"


def _canonical(value: Mapping[str, Any]) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def _utc(value: Any, field: str) -> datetime:
    if not isinstance(value, str):
        raise ValueError(f"{field} must be an ISO-8601 timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field} must be an ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return parsed.astimezone(timezone.utc)


def _fingerprint(value: Any, field: str) -> str:
    if not isinstance(value, str) or _SHA256.fullmatch(value) is None:
        raise ValueError(f"{field} must be a lowercase SHA-256 fingerprint")
    return value


def create_training_snapshot(
    *,
    snapshot_id: str,
    market_id: str,
    feature_version: str,
    label_schema: str,
    training_partition_fingerprint: str,
    source_audit_fingerprint: str,
    training_cutoff_utc: datetime,
    generated_at_utc: datetime,
    example_count: int,
) -> dict[str, Any]:
    """Create a fingerprinted snapshot descriptor for a training partition only."""
    for field, value in (
        ("snapshot_id", snapshot_id),
        ("market_id", market_id),
        ("feature_version", feature_version),
        ("label_schema", label_schema),
    ):
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{field} must be a non-empty string")
    if isinstance(example_count, bool) or not isinstance(example_count, int) or example_count < 1:
        raise ValueError("example_count must be a positive integer")
    cutoff = _aware_datetime(training_cutoff_utc, "training_cutoff_utc")
    generated = _aware_datetime(generated_at_utc, "generated_at_utc")
    if generated < cutoff:
        raise ValueError("snapshot cannot be generated before its training cutoff")
    payload = {
        "snapshot_schema": _SNAPSHOT_SCHEMA,
        "partition_scope": "train_only",
        "snapshot_id": snapshot_id.strip(),
        "market_id": market_id.strip(),
        "feature_version": feature_version.strip(),
        "label_schema": label_schema.strip(),
        "training_partition_fingerprint": _fingerprint(training_partition_fingerprint, "training_partition_fingerprint"),
        "source_audit_fingerprint": _fingerprint(source_audit_fingerprint, "source_audit_fingerprint"),
        "training_cutoff_utc": cutoff.isoformat().replace("+00:00", "Z"),
        "generated_at_utc": generated.isoformat().replace("+00:00", "Z"),
        "example_count": example_count,
    }
    return {**payload, "snapshot_fingerprint": hashlib.sha256(_canonical(payload).encode("utf-8")).hexdigest()}


def _aware_datetime(value: Any, field: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be a timezone-aware datetime")
    return value.astimezone(timezone.utc)


def _validate_snapshot(snapshot: Mapping[str, Any], name: str) -> dict[str, Any]:
    if not isinstance(snapshot, Mapping):
        raise ValueError(f"{name} must be a training snapshot mapping")
    data = dict(snapshot)
    expected = {
        "snapshot_schema", "partition_scope", "snapshot_id", "market_id", "feature_version", "label_schema",
        "training_partition_fingerprint", "source_audit_fingerprint", "training_cutoff_utc",
        "generated_at_utc", "example_count", "snapshot_fingerprint",
    }
    if set(data) != expected or data.get("snapshot_schema") != _SNAPSHOT_SCHEMA or data.get("partition_scope") != "train_only":
        raise ValueError(f"{name} does not match the {_SNAPSHOT_SCHEMA} contract")
    supplied = _fingerprint(data.pop("snapshot_fingerprint"), f"{name}.snapshot_fingerprint")
    if hashlib.sha256(_canonical(data).encode("utf-8")).hexdigest() != supplied:
        raise ValueError(f"{name} snapshot fingerprint mismatch")
    data["snapshot_fingerprint"] = supplied
    for field in ("snapshot_id", "market_id", "feature_version", "label_schema"):
        if not isinstance(data[field], str) or not data[field].strip():
            raise ValueError(f"{name}.{field} must be non-empty")
    _fingerprint(data["training_partition_fingerprint"], f"{name}.training_partition_fingerprint")
    _fingerprint(data["source_audit_fingerprint"], f"{name}.source_audit_fingerprint")
    _utc(data["training_cutoff_utc"], f"{name}.training_cutoff_utc")
    _utc(data["generated_at_utc"], f"{name}.generated_at_utc")
    if _utc(data["generated_at_utc"], f"{name}.generated_at_utc") < _utc(data["training_cutoff_utc"], f"{name}.training_cutoff_utc"):
        raise ValueError(f"{name} was generated before its training cutoff")
    if isinstance(data["example_count"], bool) or not isinstance(data["example_count"], int) or data["example_count"] < 1:
        raise ValueError(f"{name}.example_count must be a positive integer")
    return data


def assess_continuous_learning_trigger(
    previous_snapshot: Mapping[str, Any],
    current_snapshot: Mapping[str, Any],
    *,
    evaluated_at_utc: datetime,
    minimum_new_examples: int = 100,
    minimum_interval_hours: float = 168,
) -> dict[str, Any]:
    """Decide whether new training data justifies proposing a retraining cycle.

    Both descriptors must identify the same market and feature/label contracts.
    The current snapshot must be strictly newer and contain a changed training
    partition. The function never reads validation/test/holdout partitions.
    """
    previous = _validate_snapshot(previous_snapshot, "previous_snapshot")
    current = _validate_snapshot(current_snapshot, "current_snapshot")
    evaluated = _aware_datetime(evaluated_at_utc, "evaluated_at_utc")
    if isinstance(minimum_new_examples, bool) or not isinstance(minimum_new_examples, int) or minimum_new_examples < 1:
        raise ValueError("minimum_new_examples must be a positive integer")
    if isinstance(minimum_interval_hours, bool) or not isinstance(minimum_interval_hours, (int, float)) or not math.isfinite(float(minimum_interval_hours)) or minimum_interval_hours < 0:
        raise ValueError("minimum_interval_hours must be a non-negative number")
    if previous["snapshot_id"] == current["snapshot_id"]:
        raise ValueError("previous and current snapshot IDs must differ")
    for field in ("market_id", "feature_version", "label_schema"):
        if previous[field] != current[field]:
            raise ValueError(f"snapshot {field} must remain unchanged between learning cycles")
    previous_cutoff = _utc(previous["training_cutoff_utc"], "previous_snapshot.training_cutoff_utc")
    current_cutoff = _utc(current["training_cutoff_utc"], "current_snapshot.training_cutoff_utc")
    previous_generated = _utc(previous["generated_at_utc"], "previous_snapshot.generated_at_utc")
    current_generated = _utc(current["generated_at_utc"], "current_snapshot.generated_at_utc")
    if current_cutoff <= previous_cutoff or current_generated <= previous_generated:
        raise ValueError("current training snapshot must be chronologically newer")
    if evaluated < current_generated:
        raise ValueError("assessment cannot precede current snapshot generation")
    if current["training_partition_fingerprint"] == previous["training_partition_fingerprint"]:
        raise ValueError("current training partition fingerprint has not changed")
    if current["example_count"] <= previous["example_count"]:
        raise ValueError("current cumulative example count must increase")
    new_examples = current["example_count"] - previous["example_count"]
    elapsed_hours = (current_generated - previous_generated).total_seconds() / 3600
    reasons = []
    if new_examples < minimum_new_examples:
        reasons.append("new eligible training examples are below the configured threshold")
    if elapsed_hours < float(minimum_interval_hours):
        reasons.append("minimum retraining interval has not elapsed")
    eligible = not reasons
    proposal_payload = {
        "proposal_schema": _PROPOSAL_SCHEMA,
        "market_id": current["market_id"],
        "previous_snapshot_id": previous["snapshot_id"],
        "current_snapshot_id": current["snapshot_id"],
        "previous_snapshot_fingerprint": previous["snapshot_fingerprint"],
        "current_snapshot_fingerprint": current["snapshot_fingerprint"],
        "new_training_examples": new_examples,
        "minimum_new_examples": minimum_new_examples,
        "elapsed_hours": round(elapsed_hours, 6),
        "minimum_interval_hours": float(minimum_interval_hours),
        "evaluated_at_utc": evaluated.isoformat().replace("+00:00", "Z"),
        "retraining_proposed": eligible,
        "reasons": reasons,
        "research_only": True,
        "model_fit_executed": False,
        "holdout_accessed": False,
        "champion_selected": False,
        "forecasting_authorized": False,
        "production_authorized": False,
        "limitations": [
            "The caller attests that the fingerprint describes only the training partition; metadata cannot independently prove partition isolation.",
            "The trigger does not verify source rights, label correctness, representativeness, or point-in-time feature availability.",
            "A proposal is not permission to fit, evaluate, promote, forecast, or deploy a model.",
        ],
    }
    proposal_fingerprint = hashlib.sha256(_canonical(proposal_payload).encode("utf-8")).hexdigest()
    return {
        **proposal_payload,
        "proposal_id": "retrain_" + proposal_fingerprint[:24],
        "proposal_fingerprint": proposal_fingerprint,
    }


class ContinuousLearningRegistry:
    """Append-only SQLite store for continuous-learning trigger assessments."""

    def __init__(self, database: str | Path = ":memory:") -> None:
        self._db = sqlite3.connect(str(database), isolation_level=None, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("""
            CREATE TABLE IF NOT EXISTS learning_proposals (
                proposal_id TEXT PRIMARY KEY,
                proposal_fingerprint TEXT NOT NULL,
                proposal_json TEXT NOT NULL,
                recorded_at_utc TEXT NOT NULL
            )
        """)
        self._db.executescript("""
            CREATE TRIGGER IF NOT EXISTS learning_proposals_no_update
            BEFORE UPDATE ON learning_proposals
            BEGIN SELECT RAISE(ABORT, 'learning proposals are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS learning_proposals_no_delete
            BEFORE DELETE ON learning_proposals
            BEGIN SELECT RAISE(ABORT, 'learning proposals are append-only'); END;
        """)

    def close(self) -> None:
        self._db.close()

    def record(self, proposal: Mapping[str, Any]) -> str:
        if not isinstance(proposal, Mapping):
            raise ValueError("proposal must be a mapping")
        data = dict(proposal)
        proposal_id = data.get("proposal_id")
        fingerprint = data.get("proposal_fingerprint")
        if not isinstance(proposal_id, str) or not proposal_id.startswith("retrain_"):
            raise ValueError("proposal_id is invalid")
        if not isinstance(fingerprint, str) or _SHA256.fullmatch(fingerprint) is None:
            raise ValueError("proposal_fingerprint is invalid")
        payload = {key: value for key, value in data.items() if key not in {"proposal_id", "proposal_fingerprint"}}
        expected = hashlib.sha256(_canonical(payload).encode("utf-8")).hexdigest()
        if expected != fingerprint or proposal_id != "retrain_" + fingerprint[:24]:
            raise ValueError("proposal fingerprint mismatch")
        encoded = _canonical(data)
        recorded = _utc(data.get("evaluated_at_utc"), "evaluated_at_utc").isoformat().replace("+00:00", "Z")
        self._db.execute("BEGIN IMMEDIATE")
        try:
            existing = self._db.execute(
                "SELECT proposal_fingerprint, proposal_json FROM learning_proposals WHERE proposal_id = ?",
                (proposal_id,),
            ).fetchone()
            if existing is not None:
                if existing["proposal_fingerprint"] != fingerprint or existing["proposal_json"] != encoded:
                    raise ValueError("proposal ID collision with different evidence")
                self._db.execute("COMMIT")
                return proposal_id
            self._db.execute(
                "INSERT INTO learning_proposals VALUES (?, ?, ?, ?)",
                (proposal_id, fingerprint, encoded, recorded),
            )
            self._db.execute("COMMIT")
            return proposal_id
        except Exception:
            self._db.execute("ROLLBACK")
            raise

    def get(self, proposal_id: str) -> dict[str, Any]:
        row = self._db.execute(
            "SELECT proposal_json FROM learning_proposals WHERE proposal_id = ?", (proposal_id,)
        ).fetchone()
        if row is None:
            raise KeyError(proposal_id)
        return json.loads(row["proposal_json"])

    def records(self) -> tuple[dict[str, Any], ...]:
        rows = self._db.execute(
            "SELECT proposal_json FROM learning_proposals ORDER BY recorded_at_utc, proposal_id"
        ).fetchall()
        return tuple(json.loads(row["proposal_json"]) for row in rows)
