"""Tamper-evident SQLite ledger for pre-registered evaluation plans."""
from __future__ import annotations
from collections.abc import Mapping
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import uuid

from omegaplus_engine.evaluation.preregistered_plan import create_preregistered_evaluation_plan

GENESISGENESIS = "0" * 64
SHA256 = re.compile(r"[0-9a-f]{64}")


class LedgerIntegrityError(ValueError):
    """Invalid plan or broken audit chain."""


def _utc_now():
    return datetime.now(timezone.utc)


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def _validate_plan(plan):
    if not isinstance(plan, Mapping):
        raise TypeError("plan must be a mapping or plan.to_dict() result")
    supplied = dict(plan)
    try:
        _canonical(supplied)
    except (TypeError, ValueError) as exc:
        raise LedgerIntegrityError("plan must contain finite JSON-compatible values") from exc
    fingerprint = supplied.pop("plan_fingerprint", None)
    if not isinstance(fingerprint, str) or SHA256.fullmatch(fingerprint) is None:
        raise LedgerIntegrityError("invalid plan fingerprint")
    expected_keys = {
        "schema", "plan_id", "registered_at_utc", "holdout_start_utc",
        "holdout_end_utc", "candidate_ids", "baseline_candidate_id",
        "candidate_artifact_fingerprints", "dataset_fingerprint",
        "primary_metric", "metric_direction", "paired_test_method",
        "family_alpha", "minimum_holdout_rows", "hypothesis_ids",
    }
    if set(supplied) != expected_keys:
        raise LedgerIntegrityError("plan does not match the complete MODEL-18 schema")
    if supplied["schema"] != "omegaplus-preregistered-evaluation-plan-v1":
        raise LedgerIntegrityError("unsupported pre-registration plan schema")
    canonical_supplied = _canonical(supplied)
    if hashlib.sha256(canonical_supplied.encode()).hexdigest() != fingerprint:
        raise LedgerIntegrityError("plan fingerprint mismatch")

    try:
        registered = datetime.fromisoformat(supplied["registered_at_utc"].replace("Z", "+00:00"))
        start = datetime.fromisoformat(supplied["holdout_start_utc"].replace("Z", "+00:00"))
        end = datetime.fromisoformat(supplied["holdout_end_utc"].replace("Z", "+00:00"))
        artifacts = dict(supplied["candidate_artifact_fingerprints"])
        rebuilt = create_preregistered_evaluation_plan(
            plan_id=supplied["plan_id"],
            registered_at_utc=registered,
            holdout_start_utc=start,
            holdout_end_utc=end,
            candidate_ids=supplied["candidate_ids"],
            baseline_candidate_id=supplied["baseline_candidate_id"],
            candidate_artifact_fingerprints=artifacts,
            dataset_fingerprint=supplied["dataset_fingerprint"],
            primary_metric=supplied["primary_metric"],
            paired_test_method=supplied["paired_test_method"],
            family_alpha=supplied["family_alpha"],
            minimum_holdout_rows=supplied["minimum_holdout_rows"],
        )
    except (AttributeError, KeyError, TypeError, ValueError) as exc:
        raise LedgerIntegrityError("plan violates the MODEL-18 validation contract") from exc

    if _canonical(rebuilt.to_dict()) != _canonical({**supplied, "plan_fingerprint": fingerprint}):
        raise LedgerIntegrityError("plan fields are not the canonical MODEL-18 plan")
    return supplied, fingerprint, start.astimezone(timezone.utc)


def _hash_record(row):
    return hashlib.sha256(_canonical({
        "sequence": row["sequence"],
        "plan_id": row["plan_id"],
        "registered_at_utc": row["registered_at_utc"],
        "plan_fingerprint": row["plan_fingerprint"],
        "previous_record_hash": row["previous_record_hash"],
        "plan_json": row["plan_json"],
    }).encode()).hexdigest()


def _verify_rows(rows):
    previous = GENESIS
    previous_time = None
    for index, row in enumerate(rows, 1):
        if row["sequence"] != index or row["previous_record_hash"] != previous:
            raise LedgerIntegrityError(f"broken sequence or hash link at record {index}")
        try:
            plan = json.loads(row["plan_json"])
        except (json.JSONDecodeError, TypeError) as exc:
            raise LedgerIntegrityError("stored plan JSON is invalid") from exc
        data, fingerprint, start = _validate_plan(plan)
        if data["plan_id"] != row["plan_id"] or fingerprint != row["plan_fingerprint"]:
            raise LedgerIntegrityError("stored plan identity or fingerprint mismatch")
        try:
            timestamp = datetime.fromisoformat(row["registered_at_utc"].replace("Z", "+00:00"))
        except (AttributeError, TypeError, ValueError) as exc:
            raise LedgerIntegrityError("stored ledger registration timestamp is invalid") from exc
        if timestamp.tzinfo is None or timestamp.utcoffset() is None or timestamp >= start:
            raise LedgerIntegrityError("invalid registration chronology")
        declared_registration = datetime.fromisoformat(
            data["registered_at_utc"].replace("Z", "+00:00")
        )
        if timestamp.astimezone(timezone.utc) < declared_registration.astimezone(timezone.utc):
            raise LedgerIntegrityError(
                "ledger registration predates the plan's declared registration timestamp"
            )
        if previous_time is not None and timestamp < previous_time:
            raise LedgerIntegrityError("ledger timestamps are not monotonic")
        if _hash_record(row) != row["record_hash"]:
            raise LedgerIntegrityError(f"record hash mismatch at {index}")
        previous, previous_time = row["record_hash"], timestamp
    return {"valid": True, "record_count": len(rows), "head_hash": previous}



class PreregistrationLedger:
    """Append-only SQLite audit ledger with serialized writers and hash chaining.

    Database triggers deter ordinary edits but are not a security boundary
    against a database owner who can rewrite the file or remove the triggers.
    """

    def __init__(self, database):
        self.database = str(database)
        self._closed = False
        self._uri = self.database == ":memory:"
        if self._uri:
            # A named shared-cache URI keeps one in-memory database visible to
            # the short-lived connections used by each ledger operation.
            self._database_target = (
                f"file:omegaplus_preregistration_{uuid.uuid4().hex}?mode=memory&cache=shared"
            )
            self._keeper = sqlite3.connect(self._database_target, uri=True, timeout=30)
        else:
            self._database_target = self.database
            self._keeper = None
            Path(self.database).parent.mkdir(parents=True, exist_ok=True)
        with self._connection() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS preregistration_records (
                    sequence INTEGER PRIMARY KEY,
                    plan_id TEXT NOT NULL UNIQUE,
                    registered_at_utc TEXT NOT NULL,
                    plan_fingerprint TEXT NOT NULL,
                    previous_record_hash TEXT NOT NULL,
                    record_hash TEXT NOT NULL UNIQUE,
                    plan_json TEXT NOT NULL
                );
                CREATE TRIGGER IF NOT EXISTS preregistration_no_update
                BEFORE UPDATE ON preregistration_records
                BEGIN SELECT RAISE(ABORT, 'records are immutable'); END;
                CREATE TRIGGER IF NOT EXISTS preregistration_no_delete
                BEFORE DELETE ON preregistration_records
                BEGIN SELECT RAISE(ABORT, 'records are immutable'); END;
            """)

    def _connect(self):
        if self._closed:
            raise RuntimeError("ledger is closed")
        db = sqlite3.connect(
            self._database_target, timeout=30, isolation_level=None, uri=self._uri
        )
        db.row_factory = sqlite3.Row
        return db

    def close(self):
        """Close the ledger and release its shared in-memory database anchor."""
        if self._closed:
            return
        self._closed = True
        if self._keeper is not None:
            self._keeper.close()
            self._keeper = None

    def __enter__(self):
        if self._closed:
            raise RuntimeError("ledger is closed")
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.close()

    @contextmanager
    def _connection(self):
        db = self._connect()
        try:
            yield db
        finally:
            db.close()

    def register(self, plan):
        data, fingerprint, holdout_start = _validate_plan(plan)
        plan_json = _canonical({**data, "plan_fingerprint": fingerprint})
        with self._connection() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                last = db.execute("SELECT sequence, record_hash FROM preregistration_records ORDER BY sequence DESC LIMIT 1").fetchone()
                sequence = 1 if last is None else last["sequence"] + 1
                previous = GENESIS if last is None else last["record_hash"]
                now = _utc_now().astimezone(timezone.utc)
                declared_registration = datetime.fromisoformat(
                    data["registered_at_utc"].replace("Z", "+00:00")
                ).astimezone(timezone.utc)
                if now < declared_registration:
                    raise LedgerIntegrityError(
                        "ledger registration cannot precede the plan's declared registration timestamp"
                    )
                if now >= holdout_start:
                    raise LedgerIntegrityError("ledger registration time must precede holdout start")
                timestamp = now.isoformat(timespec="microseconds").replace("+00:00", "Z")
                row = {
                    "sequence": sequence, "plan_id": data["plan_id"],
                    "registered_at_utc": timestamp, "plan_fingerprint": fingerprint,
                    "previous_record_hash": previous, "plan_json": plan_json,
                }
                record_hash = _hash_record(row)
                db.execute(
                    "INSERT INTO preregistration_records VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (sequence, data["plan_id"], timestamp, fingerprint, previous, record_hash, plan_json),
                )
                db.execute("COMMIT")
            except Exception:
                db.execute("ROLLBACK")
                raise
        return {**row, "record_hash": record_hash}

    def verify(self):
        with self._connection() as db:
            rows = db.execute("SELECT * FROM preregistration_records ORDER BY sequence").fetchall()
        return _verify_rows(rows)

    def verify_plan(self, plan):
        """Verify the full ledger and exact plan in one SQLite read snapshot."""
        # Public callers pass the immutable plan dataclass; ledger storage and
        # canonical validation operate on its JSON-compatible mapping.
        to_dict = getattr(plan, "to_dict", None)
        if callable(to_dict):
            plan_data = to_dict()
        else:
            plan_data = plan
        data, fingerprint, holdout_start = _validate_plan(plan_data)
        with self._connection() as db:
            db.execute("BEGIN")
            try:
                rows = db.execute(
                    "SELECT * FROM preregistration_records ORDER BY sequence"
                ).fetchall()
                _verify_rows(rows)
                matches = [row for row in rows if row["plan_id"] == data["plan_id"]]
                if len(matches) != 1:
                    raise LedgerIntegrityError(
                        "exactly one matching preregistration record is required"
                    )
                record = dict(matches[0])
                if record["plan_fingerprint"] != fingerprint:
                    raise LedgerIntegrityError(
                        "registered plan does not exactly match the requested plan (fingerprint mismatch)"
                    )
                if _canonical(json.loads(record["plan_json"])) != _canonical({**data, "plan_fingerprint": fingerprint}):
                    raise LedgerIntegrityError(
                        "registered plan does not exactly match the requested evaluation plan"
                    )
                registered_at = datetime.fromisoformat(
                    record["registered_at_utc"].replace("Z", "+00:00")
                )
                if registered_at.tzinfo is None or registered_at.utcoffset() is None:
                    raise LedgerIntegrityError(
                        "ledger registration timestamp must be timezone-aware"
                    )
                if registered_at.astimezone(timezone.utc) >= holdout_start:
                    raise LedgerIntegrityError(
                        "ledger registration must precede protected holdout start"
                    )
                db.execute("COMMIT")
                return record
            except Exception:
                db.execute("ROLLBACK")
                raise

    def records(self):
        with self._connection() as db:
            return tuple(dict(row) for row in db.execute(
                "SELECT * FROM preregistration_records ORDER BY sequence"
            ).fetchall())
