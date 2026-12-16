"""Evidence gate for research-only retraining candidate validation.

This module validates supplied paired-evaluation evidence. It does not train
models, access holdout rows, execute statistical tests, or authorize release.
"""
from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timezone
import hashlib
import json
import math
import re
import sqlite3

_SHA256 = re.compile(r"[0-9a-f]{64}")
_SCHEMA = "omegaplus-retraining-validation-evidence-v1"


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def _timestamp(value, field):
    if not isinstance(value, str):
        raise ValueError(f"{field} must be an ISO-8601 timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field} must be an ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return parsed.astimezone(timezone.utc)


def _fingerprint(value, field):
    if not isinstance(value, str) or _SHA256.fullmatch(value) is None:
        raise ValueError(f"{field} must be a lowercase SHA-256 fingerprint")
    return value


def validate_retraining_evidence(evidence: Mapping, *, minimum_sample_size: int = 100,
                                  maximum_p_value: float = 0.05,
                                  minimum_improvement: float = 0.0) -> dict:
    """Validate an attested paired holdout result and return a non-authorizing report.

    Metric values and statistical-test outputs are consumed, not recalculated.
    """
    if not isinstance(evidence, Mapping):
        raise ValueError("evidence must be a mapping")
    data = dict(evidence)
    required = {
        "schema", "evaluation_id", "preregistration_fingerprint",
        "holdout_dataset_fingerprint", "baseline_model_fingerprint",
        "candidate_model_fingerprint", "baseline_training_data_fingerprint",
        "candidate_training_data_fingerprint", "training_cutoff_utc",
        "holdout_start_utc", "holdout_end_utc", "evaluated_at_utc",
        "paired_sample_size", "baseline_metric", "candidate_metric",
        "metric_direction", "paired_confidence_interval_lower_bound",
        "paired_test_p_value", "same_holdout_for_both_models",
        "preregistration_verified", "holdout_integrity_verified",
    }
    if set(data) != required or data.get("schema") != _SCHEMA:
        raise ValueError("evidence does not match the exact registered schema")
    for field in ("evaluation_id",):
        if not isinstance(data[field], str) or not data[field].strip():
            raise ValueError(f"{field} must be non-empty")
    for field in ("preregistration_fingerprint", "holdout_dataset_fingerprint",
                  "baseline_model_fingerprint", "candidate_model_fingerprint",
                  "baseline_training_data_fingerprint", "candidate_training_data_fingerprint"):
        _fingerprint(data[field], field)
    if data["baseline_model_fingerprint"] == data["candidate_model_fingerprint"]:
        raise ValueError("baseline and candidate model fingerprints must differ")
    if data["baseline_training_data_fingerprint"] == data["candidate_training_data_fingerprint"]:
        raise ValueError("candidate training snapshot must differ from baseline")
    train = _timestamp(data["training_cutoff_utc"], "training_cutoff_utc")
    holdout_start = _timestamp(data["holdout_start_utc"], "holdout_start_utc")
    holdout_end = _timestamp(data["holdout_end_utc"], "holdout_end_utc")
    evaluated = _timestamp(data["evaluated_at_utc"], "evaluated_at_utc")
    if holdout_end <= holdout_start or train >= holdout_start:
        raise ValueError("training cutoff must precede a valid holdout window")
    if evaluated < holdout_end:
        raise ValueError("evaluation cannot precede holdout window end")
    n = data["paired_sample_size"]
    if isinstance(n, bool) or not isinstance(n, int) or n < 1:
        raise ValueError("paired_sample_size must be a positive integer")
    if isinstance(minimum_sample_size, bool) or not isinstance(minimum_sample_size, int) or minimum_sample_size < 1:
        raise ValueError("minimum_sample_size must be a positive integer")
    if not isinstance(data["same_holdout_for_both_models"], bool) or not data["same_holdout_for_both_models"]:
        raise ValueError("baseline and candidate must use the same paired holdout")
    if not isinstance(data["preregistration_verified"], bool) or not data["preregistration_verified"]:
        raise ValueError("preregistration must be verified")
    if not isinstance(data["holdout_integrity_verified"], bool) or not data["holdout_integrity_verified"]:
        raise ValueError("holdout integrity must be verified")
    direction = data["metric_direction"]
    if direction not in {"higher_is_better", "lower_is_better"}:
        raise ValueError("metric_direction is invalid")
    for field in ("baseline_metric", "candidate_metric", "paired_confidence_interval_lower_bound", "paired_test_p_value"):
        value = data[field]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
            raise ValueError(f"{field} must be finite")
    if not 0 <= data["paired_test_p_value"] <= 1:
        raise ValueError("paired_test_p_value must be between zero and one")
    for name, value in (("maximum_p_value", maximum_p_value), ("minimum_improvement", minimum_improvement)):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
            raise ValueError(f"{name} must be finite")
    if not 0 <= maximum_p_value <= 1 or minimum_improvement < 0:
        raise ValueError("validation thresholds are invalid")
    raw_improvement = (data["candidate_metric"] - data["baseline_metric"]
                       if direction == "higher_is_better"
                       else data["baseline_metric"] - data["candidate_metric"])
    ci_lower = float(data["paired_confidence_interval_lower_bound"])
    p_value = float(data["paired_test_p_value"])
    checks = {
        "minimum_sample_size_met": n >= minimum_sample_size,
        "minimum_improvement_met": raw_improvement >= minimum_improvement,
        "confidence_interval_supports_improvement": ci_lower > 0,
        "paired_test_significant": p_value <= maximum_p_value,
        "paired_holdout_confirmed": data["same_holdout_for_both_models"],
        "preregistration_confirmed": data["preregistration_verified"],
        "holdout_integrity_confirmed": data["holdout_integrity_verified"],
        "training_precedes_holdout": train < holdout_start,
        "evaluation_after_holdout": evaluated >= holdout_end,
    }
    passed = all(checks.values())
    payload = {
        "report_schema": "omegaplus-retraining-validation-report-v1",
        "evaluation_id": data["evaluation_id"],
        "evaluated_at_utc": data["evaluated_at_utc"],
        "evidence_fingerprint": hashlib.sha256(_canonical(data).encode()).hexdigest(),
        "holdout_dataset_fingerprint": data["holdout_dataset_fingerprint"],
        "baseline_model_fingerprint": data["baseline_model_fingerprint"],
        "candidate_model_fingerprint": data["candidate_model_fingerprint"],
        "paired_sample_size": n,
        "observed_improvement": raw_improvement,
        "paired_confidence_interval_lower_bound": ci_lower,
        "paired_test_p_value": p_value,
        "checks": checks,
        "validation_passed": passed,
        "research_only": True,
        "model_fit_executed": False,
        "holdout_rows_accessed": False,
        "champion_selection_authorized": False,
        "forecasting_authorized": False,
        "production_authorized": False,
        "limitations": [
            "All evidence fields, including statistical outputs and integrity attestations, are supplied by the caller.",
            "This validator does not independently verify preregistration, holdout isolation, source lineage, or statistical calculations.",
            "A passed gate is necessary evidence only; it is not champion approval, forecasting authorization, or deployment approval.",
        ],
    }
    report_fingerprint = hashlib.sha256(_canonical(payload).encode()).hexdigest()
    return {**payload, "report_id": "retrainval_" + report_fingerprint[:24],
            "report_fingerprint": report_fingerprint}


class RetrainingValidationRegistry:
    """Append-only SQLite registry for fingerprinted retraining validation reports."""

    def __init__(self, database=":memory:"):
        self._db = sqlite3.connect(str(database), isolation_level=None, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("""CREATE TABLE IF NOT EXISTS retraining_validation_reports (
            report_id TEXT PRIMARY KEY, report_fingerprint TEXT NOT NULL,
            report_json TEXT NOT NULL, recorded_at_utc TEXT NOT NULL)""")
        self._db.executescript("""
            CREATE TRIGGER IF NOT EXISTS retraining_validation_no_update
            BEFORE UPDATE ON retraining_validation_reports
            BEGIN SELECT RAISE(ABORT, 'validation reports are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS retraining_validation_no_delete
            BEFORE DELETE ON retraining_validation_reports
            BEGIN SELECT RAISE(ABORT, 'validation reports are append-only'); END;
        """)

    def close(self):
        self._db.close()

    def record(self, report: Mapping) -> str:
        if not isinstance(report, Mapping):
            raise ValueError("report must be a mapping")
        data = dict(report)
        report_id, fingerprint = data.get("report_id"), data.get("report_fingerprint")
        if not isinstance(fingerprint, str) or _SHA256.fullmatch(fingerprint) is None:
            raise ValueError("report fingerprint is invalid")
        payload = {k: v for k, v in data.items() if k not in {"report_id", "report_fingerprint"}}
        if hashlib.sha256(_canonical(payload).encode()).hexdigest() != fingerprint:
            raise ValueError("report fingerprint mismatch")
        if report_id != "retrainval_" + fingerprint[:24]:
            raise ValueError("report ID mismatch")
        recorded = _timestamp(data["evaluated_at_utc"], "evaluated_at_utc")
        encoded = _canonical(data)
        self._db.execute("BEGIN IMMEDIATE")
        try:
            row = self._db.execute("SELECT report_fingerprint, report_json FROM retraining_validation_reports WHERE report_id=?", (report_id,)).fetchone()
            if row:
                if row["report_fingerprint"] != fingerprint or row["report_json"] != encoded:
                    raise ValueError("report ID collision")
                self._db.execute("COMMIT")
                return report_id
            self._db.execute("INSERT INTO retraining_validation_reports VALUES (?, ?, ?, ?)",
                             (report_id, fingerprint, encoded, recorded.isoformat().replace("+00:00", "Z")))
            self._db.execute("COMMIT")
            return report_id
        except Exception:
            self._db.execute("ROLLBACK")
            raise

    def records(self):
        rows = self._db.execute("SELECT report_json FROM retraining_validation_reports ORDER BY recorded_at_utc, report_id").fetchall()
        return tuple(json.loads(row["report_json"]) for row in rows)
