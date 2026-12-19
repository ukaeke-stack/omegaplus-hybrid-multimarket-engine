"""Durable, idempotent claims for operator-controlled fixture shadow runs.

The ledger records plans and one immutable execution claim per fixture. A
claim is not a forecast and does not call a model or a provider.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
from pathlib import Path
import sqlite3
import threading
from typing import Any

from omegaplus_engine.data.schema_v2 import CanonicalMatchV2
from omegaplus_engine.data.source_registry import DataSource, require_source_permission
from omegaplus_engine.validation.fixture_run_planner import (
    ELIGIBLE_STATUSES, FixtureRunDecision, FixtureRunPlan, _aware_utc,
)


def _json_digest(payload: dict[str, Any]) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _fixture_fingerprint(fixture: CanonicalMatchV2) -> str:
    kickoff = _aware_utc(fixture.kickoff_utc, "kickoff_utc").isoformat() if fixture.kickoff_utc else None
    retrieved = _aware_utc(fixture.retrieved_at_utc, "retrieved_at_utc").isoformat()
    return _json_digest({
        "fixture_id": fixture.match_id,
        "competition_id": fixture.competition_id,
        "source_id": fixture.source,
        "kickoff_utc": kickoff,
        "date_precision": fixture.date_precision,
        "home_team": fixture.home_team,
        "away_team": fixture.away_team,
        "retrieved_at_utc": retrieved,
    })


class FixtureRunLedger:
    """SQLite append-only plan/claim ledger with a unique claim per fixture.

    SQLite triggers prevent row updates/deletes, but this is not WORM storage,
    a signed audit log, or a distributed lock service.
    """

    def __init__(self, database: str | Path = ":memory:") -> None:
        self._db = sqlite3.connect(str(database), check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        self._db.executescript("""
            PRAGMA foreign_keys = ON;
            CREATE TABLE IF NOT EXISTS fixture_run_plans (
                plan_id TEXT PRIMARY KEY,
                planned_at_utc TEXT NOT NULL,
                plan_sha256 TEXT NOT NULL,
                plan_json TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS fixture_run_claims (
                claim_id TEXT PRIMARY KEY,
                fixture_id TEXT NOT NULL UNIQUE,
                plan_id TEXT NOT NULL REFERENCES fixture_run_plans(plan_id),
                fixture_fingerprint TEXT NOT NULL,
                claimed_at_utc TEXT NOT NULL,
                claim_json TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS fixture_run_execution_intents (
                claim_id TEXT PRIMARY KEY REFERENCES fixture_run_claims(claim_id),
                request_sha256 TEXT NOT NULL,
                created_at_utc TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS fixture_run_execution_receipts (
                claim_id TEXT PRIMARY KEY REFERENCES fixture_run_execution_intents(claim_id),
                forecast_id TEXT NOT NULL UNIQUE,
                model_sha256 TEXT NOT NULL,
                dataset_sha256 TEXT NOT NULL,
                over25_probability REAL NOT NULL,
                recorded_at_utc TEXT NOT NULL,
                receipt_json TEXT NOT NULL
            );
            CREATE TRIGGER IF NOT EXISTS fixture_run_execution_intents_no_update
              BEFORE UPDATE ON fixture_run_execution_intents BEGIN SELECT RAISE(ABORT, 'execution intents are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS fixture_run_execution_intents_no_delete
              BEFORE DELETE ON fixture_run_execution_intents BEGIN SELECT RAISE(ABORT, 'execution intents are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS fixture_run_execution_receipts_no_update
              BEFORE UPDATE ON fixture_run_execution_receipts BEGIN SELECT RAISE(ABORT, 'execution receipts are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS fixture_run_execution_receipts_no_delete
              BEFORE DELETE ON fixture_run_execution_receipts BEGIN SELECT RAISE(ABORT, 'execution receipts are append-only'); END;
            CREATE TABLE IF NOT EXISTS fixture_run_events (
                event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                occurred_at_utc TEXT NOT NULL,
                event_type TEXT NOT NULL,
                fixture_id TEXT NOT NULL,
                status TEXT NOT NULL,
                details_json TEXT NOT NULL
            );
            CREATE TRIGGER IF NOT EXISTS fixture_run_plans_no_update
              BEFORE UPDATE ON fixture_run_plans BEGIN SELECT RAISE(ABORT, 'plans are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS fixture_run_plans_no_delete
              BEFORE DELETE ON fixture_run_plans BEGIN SELECT RAISE(ABORT, 'plans are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS fixture_run_claims_no_update
              BEFORE UPDATE ON fixture_run_claims BEGIN SELECT RAISE(ABORT, 'claims are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS fixture_run_claims_no_delete
              BEFORE DELETE ON fixture_run_claims BEGIN SELECT RAISE(ABORT, 'claims are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS fixture_run_events_no_update
              BEFORE UPDATE ON fixture_run_events BEGIN SELECT RAISE(ABORT, 'events are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS fixture_run_events_no_delete
              BEFORE DELETE ON fixture_run_events BEGIN SELECT RAISE(ABORT, 'events are append-only'); END;
        """)

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def _event(self, *, occurred_at_utc: datetime, event_type: str,
               fixture_id: str, status: str, details: dict[str, Any]) -> None:
        self._db.execute(
            """INSERT INTO fixture_run_events
               (occurred_at_utc,event_type,fixture_id,status,details_json)
               VALUES (?,?,?,?,?)""",
            (_aware_utc(occurred_at_utc, "occurred_at_utc").isoformat(),
             event_type, fixture_id, status,
             json.dumps(details, sort_keys=True, separators=(",", ":"), allow_nan=False)),
        )

    def persist_plan(self, plan: FixtureRunPlan) -> str:
        """Persist a plan once; identical replays are idempotent."""
        planned = _aware_utc(plan.planned_at_utc, "planned_at_utc")
        payload = {
            "planned_at_utc": planned.isoformat(),
            "lookahead_seconds": plan.lookahead.total_seconds(),
            "decisions": [
                {
                    "fixture_id": item.fixture_id,
                    "competition_id": item.competition_id,
                    "source_id": item.source_id,
                    "kickoff_utc": _aware_utc(item.kickoff_utc, "kickoff_utc").isoformat()
                        if item.kickoff_utc is not None else None,
                    "status": item.status,
                    "reason": item.reason,
                }
                for item in plan.decisions
            ],
        }
        digest = _json_digest(payload)
        plan_id = "plan_" + digest[:24]
        encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
        with self._lock:
            row = self._db.execute(
                "SELECT plan_sha256 FROM fixture_run_plans WHERE plan_id=?", (plan_id,)
            ).fetchone()
            if row:
                if row["plan_sha256"] != digest:
                    raise ValueError("plan ID collision with different content")
                return plan_id
            self._db.execute("BEGIN IMMEDIATE")
            try:
                self._db.execute(
                    "INSERT INTO fixture_run_plans VALUES (?,?,?,?)",
                    (plan_id, planned.isoformat(), digest, encoded),
                )
                for decision in plan.decisions:
                    self._event(
                        occurred_at_utc=planned, event_type="plan_recorded",
                        fixture_id=decision.fixture_id, status=decision.status,
                        details={"plan_id": plan_id, "reason": decision.reason},
                    )
                self._db.execute("COMMIT")
            except Exception:
                self._db.execute("ROLLBACK")
                raise
        return plan_id

    def claim_eligible_run(
        self,
        plan_id: str,
        decision: FixtureRunDecision,
        current_fixture: CanonicalMatchV2,
        *,
        current_provider_status: str,
        source: DataSource,
        now_utc: datetime,
        max_feed_age: timedelta,
        minimum_lead: timedelta = timedelta(minutes=5),
    ) -> str:
        """Atomically claim one fixture after revalidating its live plan inputs.

        A successful claim only authorizes a downstream operator-controlled
        executor to proceed after it separately verifies model and dataset
        artifacts. No forecast is generated here.
        """
        now = _aware_utc(now_utc, "now_utc")
        if not isinstance(max_feed_age, timedelta) or max_feed_age <= timedelta(0):
            raise ValueError("max_feed_age must be positive")
        if not isinstance(minimum_lead, timedelta) or minimum_lead < timedelta(0):
            raise ValueError("minimum_lead must be non-negative")
        if decision.status != "eligible":
            raise ValueError("only an eligible plan decision can be claimed")
        if decision.fixture_id != current_fixture.match_id:
            raise ValueError("fixture identity changed since planning")
        if decision.competition_id != current_fixture.competition_id:
            raise ValueError("competition identity changed since planning")
        if decision.source_id != current_fixture.source or source.source_id != current_fixture.source:
            raise ValueError("fixture source identity changed since planning")
        if current_fixture.date_precision != "timestamp" or current_fixture.kickoff_utc is None:
            raise ValueError("timestamp-precision kickoff is required")
        kickoff = _aware_utc(current_fixture.kickoff_utc, "kickoff_utc")
        if decision.kickoff_utc is None or kickoff != _aware_utc(decision.kickoff_utc, "planned kickoff"):
            raise ValueError("kickoff changed since planning")
        retrieved = _aware_utc(current_fixture.retrieved_at_utc, "retrieved_at_utc")
        if retrieved > now or now - retrieved > max_feed_age:
            raise ValueError("fixture feed is future-dated or stale at execution time")
        status = current_provider_status.strip().casefold() if isinstance(current_provider_status, str) else ""
        if status not in ELIGIBLE_STATUSES:
            raise ValueError("fixture is no longer confirmed scheduled/not-started")
        if kickoff <= now or kickoff < now + minimum_lead:
            raise ValueError("fixture has started or is inside the minimum forecast lead time")
        if source.source_id != current_fixture.source:
            raise ValueError("registered source does not match fixture source")
        require_source_permission(source, "acquisition")

        fingerprint = _fixture_fingerprint(current_fixture)
        claim_payload = {
            "plan_id": plan_id,
            "fixture_id": current_fixture.match_id,
            "competition_id": current_fixture.competition_id,
            "source_id": current_fixture.source,
            "kickoff_utc": kickoff.isoformat(),
            "fixture_fingerprint": fingerprint,
            "claimed_at_utc": now.isoformat(),
            "next_step": "operator_executor_must_reverify_model_and_dataset_artifacts",
        }
        claim_id = "claim_" + _json_digest(claim_payload)[:24]
        encoded = json.dumps(claim_payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                plan_row = self._db.execute(
                    "SELECT plan_json FROM fixture_run_plans WHERE plan_id=?", (plan_id,)
                ).fetchone()
                if plan_row is None:
                    raise KeyError(f"unknown plan_id: {plan_id}")
                persisted_plan = json.loads(plan_row["plan_json"])
                persisted_decisions = [
                    item for item in persisted_plan["decisions"]
                    if item["fixture_id"] == decision.fixture_id
                ]
                expected_decision = {
                    "fixture_id": decision.fixture_id,
                    "competition_id": decision.competition_id,
                    "source_id": decision.source_id,
                    "kickoff_utc": _aware_utc(decision.kickoff_utc, "decision kickoff").isoformat()
                        if decision.kickoff_utc is not None else None,
                    "status": decision.status,
                    "reason": decision.reason,
                }
                if len(persisted_decisions) != 1 or persisted_decisions[0] != expected_decision:
                    raise ValueError("decision does not exactly match the persisted plan")
                if persisted_decisions[0]["status"] != "eligible":
                    raise ValueError("persisted plan did not mark this fixture eligible")
                try:
                    self._db.execute(
                        "INSERT INTO fixture_run_claims VALUES (?,?,?,?,?,?)",
                        (claim_id, current_fixture.match_id, plan_id, fingerprint, now.isoformat(), encoded),
                    )
                except sqlite3.IntegrityError as exc:
                    message = str(exc)
                    if "fixture_run_claims.fixture_id" in message or "UNIQUE constraint failed" in message:
                        raise ValueError("fixture already has an execution claim") from exc
                    raise
                self._event(
                    occurred_at_utc=now, event_type="claim_created",
                    fixture_id=current_fixture.match_id, status="claimed",
                    details={"plan_id": plan_id, "claim_id": claim_id,
                             "fixture_fingerprint": fingerprint},
                )
                self._db.execute("COMMIT")
            except Exception:
                self._db.execute("ROLLBACK")
                raise
        return claim_id

    def get_claim(self, claim_id: str) -> dict[str, Any]:
        """Read immutable claim metadata for a downstream executor."""
        if not isinstance(claim_id, str) or not claim_id.strip():
            raise ValueError("claim_id must be non-empty")
        with self._lock:
            row = self._db.execute(
                "SELECT claim_id, fixture_id, plan_id, fixture_fingerprint, claimed_at_utc, claim_json "
                "FROM fixture_run_claims WHERE claim_id=?", (claim_id,)
            ).fetchone()
        if row is None:
            raise KeyError(f"unknown claim_id: {claim_id}")
        payload = json.loads(row["claim_json"])
        if (payload.get("fixture_id") != row["fixture_id"]
                or payload.get("plan_id") != row["plan_id"]
                or payload.get("fixture_fingerprint") != row["fixture_fingerprint"]):
            raise ValueError("persisted claim metadata is inconsistent")
        return payload


    def record_execution_intent(self, claim_id: str, request_sha256: str,
                                created_at_utc: datetime) -> dict[str, Any]:
        """Persist an idempotent execution intent before writing a forecast elsewhere."""
        if not isinstance(claim_id, str) or not claim_id.strip():
            raise ValueError("claim_id must be non-empty")
        if not isinstance(request_sha256, str) or len(request_sha256) != 64 or any(
            char not in "0123456789abcdef" for char in request_sha256
        ):
            raise ValueError("request_sha256 must be a lowercase SHA-256 digest")
        created = _aware_utc(created_at_utc, "created_at_utc").isoformat()
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                if self._db.execute(
                    "SELECT 1 FROM fixture_run_claims WHERE claim_id=?", (claim_id,)
                ).fetchone() is None:
                    raise KeyError(f"unknown claim_id: {claim_id}")
                self._db.execute(
                    "INSERT OR IGNORE INTO fixture_run_execution_intents VALUES (?,?,?)",
                    (claim_id, request_sha256, created),
                )
                row = self._db.execute(
                    "SELECT request_sha256, created_at_utc FROM fixture_run_execution_intents WHERE claim_id=?",
                    (claim_id,),
                ).fetchone()
                if row["request_sha256"] != request_sha256:
                    raise ValueError("execution claim is already bound to a different request")
                self._db.execute("COMMIT")
            except Exception:
                self._db.execute("ROLLBACK")
                raise
        return {"claim_id": claim_id, "request_sha256": row["request_sha256"],
                "created_at_utc": row["created_at_utc"]}

    def get_execution_receipt(self, claim_id: str) -> dict[str, Any] | None:
        if not isinstance(claim_id, str) or not claim_id.strip():
            raise ValueError("claim_id must be non-empty")
        with self._lock:
            row = self._db.execute(
                "SELECT receipt_json FROM fixture_run_execution_receipts WHERE claim_id=?",
                (claim_id,),
            ).fetchone()
        return json.loads(row["receipt_json"]) if row is not None else None

    def record_execution_receipt(self, *, claim_id: str, forecast_id: str,
                                 model_sha256: str, dataset_sha256: str,
                                 over25_probability: float,
                                 recorded_at_utc: datetime) -> dict[str, Any]:
        """Append the completion receipt after the forecast ledger confirms persistence."""
        for name, value in (("model_sha256", model_sha256), ("dataset_sha256", dataset_sha256)):
            if not isinstance(value, str) or len(value) != 64 or any(
                char not in "0123456789abcdef" for char in value
            ):
                raise ValueError(f"{name} must be a lowercase SHA-256 digest")
        if not isinstance(forecast_id, str) or not forecast_id.strip():
            raise ValueError("forecast_id must be non-empty")
        if isinstance(over25_probability, bool) or not isinstance(over25_probability, (int, float)):
            raise ValueError("over25_probability must be finite and between 0 and 1")
        probability = float(over25_probability)
        if not math.isfinite(probability) or not 0 <= probability <= 1:
            raise ValueError("over25_probability must be finite and between 0 and 1")
        recorded = _aware_utc(recorded_at_utc, "recorded_at_utc").isoformat()
        payload = {"claim_id": claim_id, "forecast_id": forecast_id,
                   "model_sha256": model_sha256, "dataset_sha256": dataset_sha256,
                   "over25_probability": probability, "recorded_at_utc": recorded}
        encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                if self._db.execute(
                    "SELECT 1 FROM fixture_run_execution_intents WHERE claim_id=?", (claim_id,)
                ).fetchone() is None:
                    raise ValueError("execution intent must exist before its receipt")
                self._db.execute(
                    "INSERT OR IGNORE INTO fixture_run_execution_receipts VALUES (?,?,?,?,?,?,?)",
                    (claim_id, forecast_id, model_sha256, dataset_sha256, probability, recorded, encoded),
                )
                row = self._db.execute(
                    "SELECT receipt_json FROM fixture_run_execution_receipts WHERE claim_id=?",
                    (claim_id,),
                ).fetchone()
                existing = json.loads(row["receipt_json"])
                for key in ("claim_id", "forecast_id", "model_sha256", "dataset_sha256", "over25_probability"):
                    if existing[key] != payload[key]:
                        raise ValueError("execution claim already has a conflicting completion receipt")
                self._db.execute("COMMIT")
            except Exception:
                self._db.execute("ROLLBACK")
                raise
        return existing

    def counts(self) -> dict[str, int]:
        with self._lock:
            plans = self._db.execute("SELECT COUNT(*) FROM fixture_run_plans").fetchone()[0]
            claims = self._db.execute("SELECT COUNT(*) FROM fixture_run_claims").fetchone()[0]
            events = self._db.execute("SELECT COUNT(*) FROM fixture_run_events").fetchone()[0]
        return {"plans": int(plans), "claims": int(claims), "events": int(events)}
