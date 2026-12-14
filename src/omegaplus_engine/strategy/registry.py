"""Append-only SQLite registry for reproducible strategy experiments."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import threading
from typing import Any

from omegaplus_engine.strategy.contracts import ExperimentManifest, FoldComparison

_ALLOWED_TRANSITIONS = {
    "proposed": {"evaluated", "rejected"}, "evaluated": {"shadow", "approved", "rejected"},
    "shadow": {"approved", "rejected"}, "approved": {"retired"}, "rejected": set(), "retired": set(),
}


def _timestamp(value: datetime | None) -> str:
    stamp = value or datetime.now(timezone.utc)
    if stamp.tzinfo is None or stamp.utcoffset() is None:
        raise ValueError("event timestamp must be timezone-aware")
    return stamp.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


class ExperimentRegistry:
    """Persist immutable manifests and append-only lifecycle events.

    Approval is deliberately unavailable to automated actors. Promotion of a
    model into user-facing production remains a separate release decision.
    """
    def __init__(self, database: str | Path = ":memory:") -> None:
        self._connection = sqlite3.connect(str(database), check_same_thread=False, isolation_level=None)
        self._connection.row_factory = sqlite3.Row
        self._connection.execute("PRAGMA foreign_keys = ON")
        self._lock = threading.RLock()
        self._initialize()

    def _initialize(self) -> None:
        self._connection.executescript("""
            CREATE TABLE IF NOT EXISTS experiments (
                experiment_id TEXT PRIMARY KEY, candidate_id TEXT NOT NULL,
                market_id TEXT NOT NULL, manifest_json TEXT NOT NULL, created_at_utc TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS experiment_events (
                event_id TEXT PRIMARY KEY,
                experiment_id TEXT NOT NULL REFERENCES experiments(experiment_id),
                status TEXT NOT NULL CHECK(status IN ('proposed','evaluated','shadow','approved','rejected','retired')),
                actor TEXT NOT NULL, note TEXT NOT NULL, occurred_at_utc TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_experiment_events_order
                ON experiment_events(experiment_id, occurred_at_utc, event_id);
            CREATE TABLE IF NOT EXISTS experiment_fold_comparisons (
                comparison_id TEXT PRIMARY KEY,
                experiment_id TEXT NOT NULL REFERENCES experiments(experiment_id),
                fold_index INTEGER NOT NULL CHECK(fold_index >= 0),
                benchmark_id TEXT NOT NULL,
                sample_size INTEGER NOT NULL CHECK(sample_size > 0),
                comparison_json TEXT NOT NULL,
                UNIQUE(experiment_id, fold_index, benchmark_id)
            );
            CREATE TABLE IF NOT EXISTS experiment_evaluation_artifacts (
                artifact_id TEXT PRIMARY KEY,
                experiment_id TEXT NOT NULL UNIQUE REFERENCES experiments(experiment_id),
                evidence_fingerprint TEXT NOT NULL,
                evidence_json TEXT NOT NULL,
                recorded_at_utc TEXT NOT NULL
            );
            CREATE TRIGGER IF NOT EXISTS experiment_evaluation_artifacts_no_update
                BEFORE UPDATE ON experiment_evaluation_artifacts
                BEGIN SELECT RAISE(ABORT, 'evaluation artifacts are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS experiment_evaluation_artifacts_no_delete
                BEFORE DELETE ON experiment_evaluation_artifacts
                BEGIN SELECT RAISE(ABORT, 'evaluation artifacts are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS experiment_fold_comparisons_no_update
                BEFORE UPDATE ON experiment_fold_comparisons
                BEGIN SELECT RAISE(ABORT, 'fold comparisons are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS experiment_fold_comparisons_no_delete
                BEFORE DELETE ON experiment_fold_comparisons
                BEGIN SELECT RAISE(ABORT, 'fold comparisons are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS experiments_no_update BEFORE UPDATE ON experiments
                BEGIN SELECT RAISE(ABORT, 'experiment manifests are immutable'); END;
            CREATE TRIGGER IF NOT EXISTS experiments_no_delete BEFORE DELETE ON experiments
                BEGIN SELECT RAISE(ABORT, 'experiment manifests are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS experiment_events_no_update BEFORE UPDATE ON experiment_events
                BEGIN SELECT RAISE(ABORT, 'experiment events are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS experiment_events_no_delete BEFORE DELETE ON experiment_events
                BEGIN SELECT RAISE(ABORT, 'experiment events are append-only'); END;
        """)

    def close(self) -> None:
        with self._lock:
            self._connection.close()

    def register(self, manifest: ExperimentManifest, *, created_at_utc: datetime | None = None) -> str:
        """Register a manifest; an identical retry is idempotent."""
        if not isinstance(manifest, ExperimentManifest):
            raise ValueError("manifest must be an ExperimentManifest")
        created = _timestamp(created_at_utc)
        with self._lock:
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                existing = self._connection.execute(
                    "SELECT manifest_json FROM experiments WHERE experiment_id = ?", (manifest.experiment_id,)
                ).fetchone()
                if existing is not None:
                    if existing["manifest_json"] != manifest.manifest_json:
                        raise ValueError("experiment_id collision with different manifest")
                    self._connection.execute("COMMIT")
                    return manifest.experiment_id
                self._connection.execute("INSERT INTO experiments VALUES (?, ?, ?, ?, ?)",
                    (manifest.experiment_id, manifest.candidate.candidate_id, manifest.candidate.market_id,
                     manifest.manifest_json, created))
                self._append_event_locked(manifest.experiment_id, "proposed", "system",
                                          "manifest registered before evaluation", created)
                self._connection.execute("COMMIT")
                return manifest.experiment_id
            except Exception:
                self._connection.execute("ROLLBACK")
                raise

    def record_event(self, experiment_id: str, status: str, *, actor: str, note: str,
                     occurred_at_utc: datetime | None = None, human_approval: bool = False) -> str:
        """Append a lifecycle event; never edit prior evidence."""
        if status not in _ALLOWED_TRANSITIONS:
            raise ValueError("unsupported experiment status")
        if not isinstance(experiment_id, str) or not experiment_id.strip():
            raise ValueError("experiment_id must be non-empty")
        if not isinstance(actor, str) or not actor.strip():
            raise ValueError("actor must be non-empty")
        if not isinstance(note, str) or not note.strip():
            raise ValueError("note must be non-empty")
        if status == "approved" and (not human_approval or actor.strip().casefold() == "system"):
            raise ValueError("approval requires explicit human approval and a human actor")
        occurred = _timestamp(occurred_at_utc)
        with self._lock:
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                current = self._connection.execute(
                    "SELECT status FROM experiment_events WHERE experiment_id = ? ORDER BY rowid DESC LIMIT 1",
                    (experiment_id,),
                ).fetchone()
                if current is None:
                    exists = self._connection.execute("SELECT 1 FROM experiments WHERE experiment_id = ?",
                                                      (experiment_id,)).fetchone()
                    if exists is None:
                        raise KeyError(f"unknown experiment_id: {experiment_id}")
                    raise ValueError("registered experiment has no lifecycle event")
                previous = current["status"]
                event_id = self._event_id(experiment_id, status, actor.strip(), note.strip(), occurred)
                duplicate = self._connection.execute(
                    "SELECT 1 FROM experiment_events WHERE event_id = ?", (event_id,)
                ).fetchone()
                if duplicate is not None:
                    self._connection.execute("COMMIT")
                    return event_id
                previous_event = self._connection.execute(
                    "SELECT occurred_at_utc FROM experiment_events WHERE experiment_id = ? "
                    "ORDER BY rowid DESC LIMIT 1", (experiment_id,)
                ).fetchone()
                if occurred < previous_event["occurred_at_utc"]:
                    raise ValueError("event timestamps must be non-decreasing")
                if status == "evaluated":
                    experiment = self._connection.execute(
                        "SELECT manifest_json FROM experiments WHERE experiment_id = ?", (experiment_id,)
                    ).fetchone()
                    frozen = json.loads(experiment["manifest_json"])
                    expected = len(frozen["evaluation_windows"]) * len(frozen["benchmark_ids"])
                    actual = self._connection.execute(
                        "SELECT COUNT(*) FROM experiment_fold_comparisons WHERE experiment_id = ?",
                        (experiment_id,),
                    ).fetchone()[0]
                    if actual != expected:
                        raise ValueError(f"evaluation requires {expected} fold comparisons; found {actual}")
                    artifact = self._connection.execute(
                        "SELECT 1 FROM experiment_evaluation_artifacts WHERE experiment_id = ?",
                        (experiment_id,),
                    ).fetchone()
                    if artifact is None:
                        raise ValueError("evaluation requires a persisted complete evidence artifact")
                if status not in _ALLOWED_TRANSITIONS[previous]:
                    raise ValueError(f"invalid experiment transition: {previous} -> {status}")
                event_id = self._append_event_locked(experiment_id, status, actor.strip(), note.strip(), occurred)
                self._connection.execute("COMMIT")
                return event_id
            except Exception:
                self._connection.execute("ROLLBACK")
                raise

    def record_fold_comparison(self, experiment_id: str, comparison: FoldComparison) -> str:
        """Append one immutable comparison for a pre-registered fold and benchmark."""
        if not isinstance(experiment_id, str) or not experiment_id.strip():
            raise ValueError("experiment_id must be non-empty")
        if not isinstance(comparison, FoldComparison):
            raise ValueError("comparison must be a FoldComparison")
        payload = comparison.to_dict()
        encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
        comparison_id = "comparison_" + hashlib.sha256(
            json.dumps(
                {"experiment_id": experiment_id, "comparison": payload},
                sort_keys=True, separators=(",", ":"), allow_nan=False,
            ).encode("utf-8")
        ).hexdigest()[:24]
        evaluated = _timestamp(comparison.evaluated_at_utc)
        with self._lock:
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                row = self._connection.execute(
                    "SELECT manifest_json FROM experiments WHERE experiment_id = ?", (experiment_id,)
                ).fetchone()
                if row is None:
                    raise KeyError(f"unknown experiment_id: {experiment_id}")
                manifest = json.loads(row["manifest_json"])
                if comparison.fold_index >= len(manifest["evaluation_windows"]):
                    raise ValueError("fold_index is outside the pre-registered evaluation windows")
                if comparison.benchmark_id not in manifest["benchmark_ids"]:
                    raise ValueError("benchmark_id is not a pre-registered benchmark")
                window_end = manifest["evaluation_windows"][comparison.fold_index]["end_utc"]
                if evaluated < window_end:
                    raise ValueError("comparison was recorded before its evaluation window ends")
                existing = self._connection.execute(
                    "SELECT comparison_id, comparison_json FROM experiment_fold_comparisons "
                    "WHERE experiment_id = ? AND fold_index = ? AND benchmark_id = ?",
                    (experiment_id, comparison.fold_index, comparison.benchmark_id),
                ).fetchone()
                if existing is not None:
                    if existing["comparison_json"] != encoded:
                        raise ValueError("conflicting fold comparison already exists")
                    self._connection.execute("COMMIT")
                    return existing["comparison_id"]
                current = self._connection.execute(
                    "SELECT status FROM experiment_events WHERE experiment_id = ? ORDER BY rowid DESC LIMIT 1",
                    (experiment_id,),
                ).fetchone()
                if current is None:
                    raise ValueError("registered experiment has no lifecycle event")
                if current["status"] != "proposed":
                    raise ValueError("fold comparisons can only be recorded while experiment is proposed")
                self._connection.execute(
                    "INSERT INTO experiment_fold_comparisons "
                    "(comparison_id, experiment_id, fold_index, benchmark_id, sample_size, comparison_json) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (comparison_id, experiment_id, comparison.fold_index, comparison.benchmark_id,
                     comparison.sample_size, encoded),
                )
                self._connection.execute("COMMIT")
                return comparison_id
            except Exception:
                self._connection.execute("ROLLBACK")
                raise

    def record_evaluation_artifact(
        self, experiment_id: str, evidence: dict[str, Any], *, recorded_at_utc: datetime
    ) -> str:
        """Persist the complete match-level evaluation output exactly once."""
        if not isinstance(experiment_id, str) or not experiment_id.strip():
            raise ValueError("experiment_id must be non-empty")
        if not isinstance(evidence, dict):
            raise ValueError("evidence must be a dictionary")
        fingerprint = evidence.get("evidence_fingerprint")
        if not isinstance(fingerprint, str) or not fingerprint.startswith("sha256:"):
            raise ValueError("evidence must include a SHA-256 evidence_fingerprint")
        recorded = _timestamp(recorded_at_utc)
        encoded = json.dumps(evidence, sort_keys=True, separators=(",", ":"), allow_nan=False)
        artifact_id = "evaluation_" + hashlib.sha256(
            json.dumps({"experiment_id": experiment_id, "evidence": evidence},
                       sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
        ).hexdigest()[:24]
        with self._lock:
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                current = self._connection.execute(
                    "SELECT status FROM experiment_events WHERE experiment_id = ? ORDER BY rowid DESC LIMIT 1",
                    (experiment_id,),
                ).fetchone()
                if current is None:
                    raise KeyError(f"unknown experiment_id: {experiment_id}")
                existing = self._connection.execute(
                    "SELECT artifact_id, evidence_json FROM experiment_evaluation_artifacts WHERE experiment_id = ?",
                    (experiment_id,),
                ).fetchone()
                if existing is not None:
                    if existing["evidence_json"] != encoded:
                        raise ValueError("conflicting evaluation artifact already exists")
                    self._connection.execute("COMMIT")
                    return existing["artifact_id"]
                if current["status"] != "proposed":
                    raise ValueError("evaluation artifacts can only be recorded while experiment is proposed")
                self._connection.execute(
                    "INSERT INTO experiment_evaluation_artifacts "
                    "(artifact_id, experiment_id, evidence_fingerprint, evidence_json, recorded_at_utc) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (artifact_id, experiment_id, fingerprint, encoded, recorded),
                )
                self._connection.execute("COMMIT")
                return artifact_id
            except Exception:
                self._connection.execute("ROLLBACK")
                raise
    def get_verified_cohort_ranking(self, experiment_ids: list[str] | tuple[str, ...]) -> list[dict[str, Any]]:
        """Return cohort ranking only after independently verifying every persisted artifact.

        The method reconstructs the original cohort evidence fingerprint from the
        immutable per-candidate artifacts. Caller-supplied ranking flags are never
        accepted as evidence by this boundary.
        """
        if isinstance(experiment_ids, (str, bytes)):
            raise ValueError("experiment_ids must be an ordered sequence of experiment IDs")
        identifiers = tuple(experiment_ids)
        if not identifiers or any(not isinstance(item, str) or not item.strip() for item in identifiers):
            raise ValueError("experiment_ids must contain non-empty IDs")
        if len(set(identifiers)) != len(identifiers):
            raise ValueError("experiment_ids must be unique")

        records = [self.get(item) for item in identifiers]
        if any(item["status"] != "evaluated" for item in records):
            raise ValueError("every cohort experiment must have evaluated lifecycle status")
        candidate_ids = [item["candidate_id"] for item in records]
        if len(set(candidate_ids)) != len(candidate_ids):
            raise ValueError("cohort experiment candidates must be unique")
        market_ids = {item["market_id"] for item in records}
        if len(market_ids) != 1:
            raise ValueError("cohort experiments must share one market")

        artifacts = []
        for record in records:
            artifact = record["evaluation_artifact"]
            if artifact is None:
                raise ValueError("cohort experiment is missing its persisted evaluation artifact")
            evidence = artifact["evidence"]
            claimed = evidence.get("evidence_fingerprint")
            if not isinstance(claimed, str) or not claimed.startswith("sha256:"):
                raise ValueError("evaluation artifact has no valid evidence fingerprint")
            if evidence.get("candidate_id") != record["candidate_id"]:
                raise ValueError("evaluation artifact candidate identity does not match its manifest")
            if evidence.get("market_id") != record["market_id"]:
                raise ValueError("evaluation artifact market does not match its manifest")
            evaluation = dict(evidence)
            for key in (
                "candidate_ids", "ranking", "familywise_adjusted_confidence_level",
                "comparison_count", "requested_confidence_level", "cohort_evidence_fingerprint", "evidence_fingerprint",
            ):
                evaluation.pop(key, None)
            # The cohort runner overwrites the per-candidate fingerprint with an
            # artifact fingerprint. Rebuild the original rolling-origin object
            # and its inner fingerprint before verifying the enclosing artifact.
            evaluation["status"] = "research_evaluation_not_promotion_evidence"
            evaluation["promotion_eligible"] = False
            evaluation_payload = dict(evaluation)
            evaluation_payload.pop("status", None)
            evaluation_payload.pop("promotion_eligible", None)
            inner_fingerprint = "sha256:" + hashlib.sha256(
                json.dumps(evaluation_payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
            ).hexdigest()
            evaluation["evidence_fingerprint"] = inner_fingerprint
            payload = dict(evidence)
            payload["evidence_fingerprint"] = inner_fingerprint
            actual = "sha256:" + hashlib.sha256(
                json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
            ).hexdigest()
            if claimed != actual or artifact["evidence_fingerprint"] != claimed:
                raise ValueError("evaluation artifact fingerprint verification failed")
            artifacts.append((evidence, evaluation))

        first = artifacts[0][0]
        expected_ids = first.get("candidate_ids")
        ranking = first.get("ranking")
        cohort_fingerprint = first.get("cohort_evidence_fingerprint")
        adjusted = first.get("familywise_adjusted_confidence_level")
        requested = first.get("requested_confidence_level")
        comparison_count = first.get("comparison_count")
        benchmark_id = first.get("champion_candidate_id")
        if expected_ids != candidate_ids:
            raise ValueError("registered experiment order does not match the frozen cohort candidate order")
        if not isinstance(ranking, list) or not ranking:
            raise ValueError("persisted cohort ranking is missing")
        if (not isinstance(cohort_fingerprint, str) or not cohort_fingerprint.startswith("sha256:")
                or isinstance(comparison_count, bool) or not isinstance(comparison_count, int)
                or comparison_count < 1 or isinstance(adjusted, bool)
                or not isinstance(adjusted, (int, float)) or not 0.5 < adjusted < 1
                or isinstance(requested, bool) or not isinstance(requested, (int, float))
                or not 0.5 < requested < 1):
            raise ValueError("persisted cohort statistical metadata is invalid")

        for evidence, _evaluation in artifacts:
            if (evidence.get("candidate_ids") != expected_ids
                    or evidence.get("ranking") != ranking
                    or evidence.get("cohort_evidence_fingerprint") != cohort_fingerprint
                    or evidence.get("familywise_adjusted_confidence_level") != adjusted
                    or evidence.get("requested_confidence_level") != requested
                    or evidence.get("comparison_count") != comparison_count
                    or evidence.get("champion_candidate_id") != benchmark_id):
                raise ValueError("candidate artifacts do not describe one identical evaluation cohort")
        ranking_ids = [row.get("candidate_id") for row in ranking if isinstance(row, dict)]
        ranks = [row.get("rank") for row in ranking if isinstance(row, dict)]
        if (len(ranking_ids) != len(candidate_ids) or set(ranking_ids) != set(candidate_ids)
                or len(set(ranks)) != len(ranks) or any(isinstance(rank, bool) or not isinstance(rank, int) or rank < 1 for rank in ranks)):
            raise ValueError("persisted ranking identities or ranks are invalid")
        for row in ranking:
            robust = row.get("beats_benchmark_on_both_metrics_with_adjusted_intervals")
            if not isinstance(robust, bool) or row.get("research_status") != "candidate_research_rank_only":
                raise ValueError("persisted ranking decision is not a valid research-only interval result")
            if row.get("comparison_count") != comparison_count or row.get("familywise_adjusted_confidence_level") != adjusted:
                raise ValueError("ranking row statistical metadata is inconsistent")

        expected_adjusted = 1.0 - (1.0 - float(requested)) / comparison_count
        if expected_adjusted != adjusted:
            raise ValueError("persisted family-wise confidence adjustment is inconsistent")
        reconstructed = {
            "market_id": next(iter(market_ids)),
            "candidate_ids": expected_ids,
            "benchmark_candidate_id": benchmark_id,
            "requested_confidence_level": requested,
            "familywise_adjusted_confidence_level": adjusted,
            "comparison_count": comparison_count,
            "ranking": ranking,
            "candidate_evaluations": [evaluation for _evidence, evaluation in artifacts],
            "promotion_eligible": False,
            "status": "research_cohort_not_promotion_evidence",
        }
        fingerprint = "sha256:" + hashlib.sha256(
            json.dumps(reconstructed, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
        ).hexdigest()
        if fingerprint != cohort_fingerprint:
            raise ValueError("cohort evidence fingerprint verification failed")
        return [dict(row) for row in ranking]

    @staticmethod
    def _event_id(experiment_id: str, status: str, actor: str, note: str, occurred: str) -> str:
        payload = {"experiment_id": experiment_id, "status": status, "actor": actor,
                   "note": note, "occurred_at_utc": occurred}
        return "event_" + hashlib.sha256(
            json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()[:24]

    def _append_event_locked(self, experiment_id: str, status: str, actor: str, note: str, occurred: str) -> str:
        event_id = self._event_id(experiment_id, status, actor, note, occurred)
        self._connection.execute("INSERT INTO experiment_events VALUES (?, ?, ?, ?, ?, ?)",
                                 (event_id, experiment_id, status, actor, note, occurred))
        return event_id

    def get(self, experiment_id: str) -> dict[str, Any]:
        with self._lock:
            row = self._connection.execute("SELECT * FROM experiments WHERE experiment_id = ?",
                                           (experiment_id,)).fetchone()
            if row is None:
                raise KeyError(f"unknown experiment_id: {experiment_id}")
            events = self._connection.execute(
                "SELECT event_id, status, actor, note, occurred_at_utc FROM experiment_events "
                "WHERE experiment_id = ? ORDER BY rowid", (experiment_id,)
            ).fetchall()
            comparisons = self._connection.execute(
                "SELECT comparison_id, comparison_json FROM experiment_fold_comparisons "
                "WHERE experiment_id = ? ORDER BY fold_index, benchmark_id", (experiment_id,)
            ).fetchall()
            artifact = self._connection.execute(
                "SELECT artifact_id, evidence_fingerprint, evidence_json, recorded_at_utc "
                "FROM experiment_evaluation_artifacts WHERE experiment_id = ?", (experiment_id,)
            ).fetchone()
        return {"experiment_id": row["experiment_id"], "candidate_id": row["candidate_id"],
                "market_id": row["market_id"], "manifest": json.loads(row["manifest_json"]),
                "created_at_utc": row["created_at_utc"],
                "status": events[-1]["status"] if events else None,
                "events": [dict(event) for event in events],
                "fold_comparisons": [
                    {"comparison_id": item["comparison_id"], **json.loads(item["comparison_json"])}
                    for item in comparisons
                ],
                "evaluation_artifact": (
                    {"artifact_id": artifact["artifact_id"],
                     "evidence_fingerprint": artifact["evidence_fingerprint"],
                     "recorded_at_utc": artifact["recorded_at_utc"],
                     "evidence": json.loads(artifact["evidence_json"])}
                    if artifact is not None else None
                )}

    def list_experiments(self, *, market_id: str | None = None, status: str | None = None) -> list[dict[str, Any]]:
        """List experiments in deterministic creation order."""
        query = ("SELECT e.experiment_id FROM experiments e JOIN experiment_events v "
                 "ON v.experiment_id = e.experiment_id WHERE v.rowid = "
                 "(SELECT MAX(v2.rowid) FROM experiment_events v2 WHERE v2.experiment_id = e.experiment_id)")
        params: list[Any] = []
        if market_id is not None:
            query += " AND e.market_id = ?"
            params.append(market_id)
        if status is not None:
            if status not in _ALLOWED_TRANSITIONS:
                raise ValueError("unsupported experiment status")
            query += " AND v.status = ?"
            params.append(status)
        query += " ORDER BY e.created_at_utc, e.experiment_id"
        with self._lock:
            ids = [row[0] for row in self._connection.execute(query, params).fetchall()]
        return [self.get(item) for item in ids]
