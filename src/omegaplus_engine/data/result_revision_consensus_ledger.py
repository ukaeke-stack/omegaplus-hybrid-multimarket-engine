"""Append-only source observations and revision-aware result consensus.

This ledger preserves every trusted provider observation, including corrected
scores. Consensus is a current view over each source's latest observation; it
never deletes or rewrites earlier evidence and is not training eligibility.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
from contextlib import contextmanager
import json
from pathlib import Path
import sqlite3
import threading

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.results_verification import ResultSourceTrustPolicy


def _utc(value: datetime, field: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc)


@dataclass(frozen=True, slots=True)
class ResultObservationReceipt:
    observation_fingerprint: str
    source_id: str
    fixture_id: str
    source_revision: int
    duplicate: bool


@dataclass(frozen=True, slots=True)
class ResultRevisionDecision:
    status: str
    reason_code: str
    fixture_id: str
    latest_source_ids: tuple[str, ...]
    score: tuple[int, int] | None
    consensus_fingerprint: str | None
    policy_version: str
    research_eligible: bool = False


class ResultRevisionConsensusLedger:
    """Persist source-level result revisions and compute fail-closed consensus."""

    def __init__(self, database: str | Path = ":memory:") -> None:
        self._database = str(database)
        self._uri = self._database == ":memory:"
        self._anchor = None
        if self._uri:
            self._database = f"file:result-revision-ledger-{id(self)}?mode=memory&cache=shared"
            self._anchor = sqlite3.connect(self._database, uri=True, timeout=10)
        self._lock = threading.RLock()
        with self._connect() as db:
            if not self._uri:
                db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS result_observations (
                    sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                    observation_fingerprint TEXT NOT NULL UNIQUE,
                    fixture_id TEXT NOT NULL,
                    source_id TEXT NOT NULL,
                    policy_version TEXT NOT NULL,
                    independence_group TEXT NOT NULL,
                    competition TEXT NOT NULL,
                    home_team TEXT NOT NULL,
                    away_team TEXT NOT NULL,
                    kickoff_utc TEXT NOT NULL,
                    home_goals INTEGER NOT NULL CHECK(home_goals >= 0),
                    away_goals INTEGER NOT NULL CHECK(away_goals >= 0),
                    retrieved_at_utc TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS result_observations_fixture_idx
                    ON result_observations(fixture_id, policy_version, source_id, sequence);
                CREATE TABLE IF NOT EXISTS result_trust_policy_snapshots (
                    policy_version TEXT PRIMARY KEY,
                    policy_fingerprint TEXT NOT NULL
                );
                CREATE TRIGGER IF NOT EXISTS result_observations_no_update
                    BEFORE UPDATE ON result_observations
                    BEGIN SELECT RAISE(ABORT, 'result observations are append-only'); END;
                CREATE TRIGGER IF NOT EXISTS result_observations_no_delete
                    BEFORE DELETE ON result_observations
                    BEGIN SELECT RAISE(ABORT, 'result observations are append-only'); END;
            """)

    @contextmanager
    def _connect(self):
        db = sqlite3.connect(self._database, timeout=10, uri=self._uri)
        db.row_factory = sqlite3.Row
        try:
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    @staticmethod
    def _fingerprint(payload: dict[str, object]) -> str:
        encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
        return "sha256:" + hashlib.sha256(encoded.encode("utf-8")).hexdigest()

    @staticmethod
    def _policy_fingerprint(policy: ResultSourceTrustPolicy) -> str:
        payload = {
            "policy_version": policy.policy_version,
            "trusted_source_ids": sorted(policy.trusted_source_ids),
            "minimum_independent_sources": policy.minimum_independent_sources,
            "source_independence_groups": (
                dict(sorted(policy.source_independence_groups.items()))
                if policy.source_independence_groups is not None else None
            ),
        }
        return ResultRevisionConsensusLedger._fingerprint(payload)

    @staticmethod
    def _ensure_policy_snapshot(db: sqlite3.Connection, policy: ResultSourceTrustPolicy) -> None:
        fingerprint = ResultRevisionConsensusLedger._policy_fingerprint(policy)
        existing = db.execute(
            "SELECT policy_fingerprint FROM result_trust_policy_snapshots WHERE policy_version=?",
            (policy.policy_version,),
        ).fetchone()
        if existing is not None and existing["policy_fingerprint"] != fingerprint:
            raise ValueError(
                "trust policy configuration changed without a policy_version increment"
            )
        if existing is None:
            db.execute(
                "INSERT INTO result_trust_policy_snapshots(policy_version,policy_fingerprint) VALUES (?,?)",
                (policy.policy_version, fingerprint),
            )

    def append(self, record: MatchRecord, policy: ResultSourceTrustPolicy) -> ResultObservationReceipt:
        if not isinstance(record, MatchRecord):
            raise TypeError("record must be a MatchRecord")
        if not isinstance(policy, ResultSourceTrustPolicy):
            raise TypeError("policy must be a ResultSourceTrustPolicy")
        for name in ("match_id", "competition", "home_team", "away_team", "source"):
            value = getattr(record, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be a non-empty string")
        source = record.source.strip()
        if source not in policy.trusted_source_ids:
            raise ValueError(f"untrusted result source: {source}")
        if isinstance(record.home_goals, bool) or not isinstance(record.home_goals, int) or record.home_goals < 0:
            raise ValueError("home_goals must be a non-negative integer")
        if isinstance(record.away_goals, bool) or not isinstance(record.away_goals, int) or record.away_goals < 0:
            raise ValueError("away_goals must be a non-negative integer")
        kickoff = _utc(record.kickoff_utc, "kickoff_utc")
        retrieved = _utc(record.retrieved_at_utc, "retrieved_at_utc")
        if retrieved < kickoff:
            raise ValueError("retrieved_at_utc cannot precede kickoff_utc")
        group = (
            policy.source_independence_groups[source]
            if policy.source_independence_groups is not None else source
        )
        payload = {
            "fixture_id": record.match_id.strip(),
            "source_id": source,
            "policy_version": policy.policy_version,
            "independence_group": group,
            "competition": record.competition.strip(),
            "home_team": record.home_team.strip(),
            "away_team": record.away_team.strip(),
            "kickoff_utc": kickoff.isoformat(),
            "home_goals": record.home_goals,
            "away_goals": record.away_goals,
            "retrieved_at_utc": retrieved.isoformat(),
        }
        fingerprint = self._fingerprint(payload)
        with self._lock, self._connect() as db:
            self._ensure_policy_snapshot(db, policy)
            prior = db.execute(
                "SELECT sequence FROM result_observations WHERE observation_fingerprint=?",
                (fingerprint,),
            ).fetchone()
            if prior:
                revision = db.execute(
                    """SELECT COUNT(*) AS n FROM result_observations
                       WHERE fixture_id=? AND source_id=? AND policy_version=?
                         AND sequence<=?""",
                    (payload["fixture_id"], source, policy.policy_version, prior["sequence"]),
                ).fetchone()["n"]
                return ResultObservationReceipt(fingerprint, source, payload["fixture_id"], revision, True)
            revision = db.execute(
                """SELECT COUNT(*) AS n FROM result_observations
                   WHERE fixture_id=? AND source_id=? AND policy_version=?""",
                (payload["fixture_id"], source, policy.policy_version),
            ).fetchone()["n"] + 1
            db.execute(
                """INSERT INTO result_observations
                   (observation_fingerprint,fixture_id,source_id,policy_version,
                    independence_group,competition,home_team,away_team,kickoff_utc,
                    home_goals,away_goals,retrieved_at_utc)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                (fingerprint, payload["fixture_id"], source, policy.policy_version,
                 group, payload["competition"], payload["home_team"], payload["away_team"],
                 payload["kickoff_utc"], record.home_goals, record.away_goals,
                 payload["retrieved_at_utc"]),
            )
        return ResultObservationReceipt(fingerprint, source, payload["fixture_id"], revision, False)

    def history(self, fixture_id: str, *, policy_version: str | None = None) -> list[dict[str, object]]:
        if not isinstance(fixture_id, str) or not fixture_id.strip():
            raise ValueError("fixture_id must be non-empty")
        query = "SELECT * FROM result_observations WHERE fixture_id=?"
        args: list[object] = [fixture_id.strip()]
        if policy_version is not None:
            query += " AND policy_version=?"
            args.append(policy_version)
        query += " ORDER BY sequence"
        with self._lock, self._connect() as db:
            rows = db.execute(query, args).fetchall()
        return [dict(row) for row in rows]

    def evaluate(self, fixture_id: str, policy: ResultSourceTrustPolicy) -> ResultRevisionDecision:
        if not isinstance(policy, ResultSourceTrustPolicy):
            raise TypeError("policy must be a ResultSourceTrustPolicy")
        if not isinstance(fixture_id, str) or not fixture_id.strip():
            raise ValueError("fixture_id must be non-empty")
        with self._lock, self._connect() as db:
            self._ensure_policy_snapshot(db, policy)
        rows = self.history(fixture_id, policy_version=policy.policy_version)
        if not rows:
            return ResultRevisionDecision(
                "pending", "no_observations", fixture_id, (), None, None, policy.policy_version
            )
        by_source: dict[str, list[dict[str, object]]] = {}
        for row in rows:
            by_source.setdefault(str(row["source_id"]), []).append(row)
        latest: dict[str, dict[str, object]] = {}
        for source_id, observations in by_source.items():
            newest_timestamp = max(str(row["retrieved_at_utc"]) for row in observations)
            newest = [
                row for row in observations
                if str(row["retrieved_at_utc"]) == newest_timestamp
            ]
            # Multiple distinct revisions claiming the same latest observation
            # time have no defensible ordering. Do not break the tie by insert
            # sequence: delayed ingestion order is not source revision order.
            if len({str(row["observation_fingerprint"]) for row in newest}) > 1:
                return ResultRevisionDecision(
                    "conflict", "source_revision_timestamp_conflict", fixture_id,
                    tuple(sorted(by_source)), None, None, policy.policy_version,
                )
            latest[source_id] = newest[0]
        current = list(latest.values())
        sources = tuple(sorted(latest))
        groups = {str(row["independence_group"]) for row in current}
        if len(groups) < policy.minimum_independent_sources:
            return ResultRevisionDecision(
                "pending", "insufficient_independent_sources", fixture_id,
                sources, None, None, policy.policy_version,
            )
        identities = {
            (row["competition"], row["home_team"], row["away_team"], row["kickoff_utc"])
            for row in current
        }
        if len(identities) != 1:
            return ResultRevisionDecision(
                "conflict", "fixture_identity_conflict", fixture_id,
                sources, None, None, policy.policy_version,
            )
        scores = {(int(row["home_goals"]), int(row["away_goals"])) for row in current}
        if len(scores) != 1:
            return ResultRevisionDecision(
                "conflict", "score_conflict", fixture_id,
                sources, None, None, policy.policy_version,
            )
        score = next(iter(scores))
        identity = next(iter(identities))
        consensus_payload = {
            "fixture_id": fixture_id,
            "policy_version": policy.policy_version,
            "competition": identity[0],
            "home_team": identity[1],
            "away_team": identity[2],
            "kickoff_utc": identity[3],
            "score": {"home": score[0], "away": score[1]},
            "sources": [
                {
                    "source_id": str(row["source_id"]),
                    "observation_fingerprint": str(row["observation_fingerprint"]),
                    "retrieved_at_utc": str(row["retrieved_at_utc"]),
                }
                for row in sorted(current, key=lambda item: str(item["source_id"]))
            ],
        }
        return ResultRevisionDecision(
            "consensus", "independent_sources_agree", fixture_id, sources,
            score, self._fingerprint(consensus_payload), policy.policy_version,
        )



@dataclass(frozen=True, slots=True)
class VerifiedObservationIngestion:
    gate_decision: object
    observation_receipt: ResultObservationReceipt | None
    reason_code: str


def ingest_verified_result_observation(
    *,
    poll_ledger,
    binding_registry,
    consensus_ledger: ResultRevisionConsensusLedger,
    provider_id: str,
    provider_fixture_id: str,
    verified_payload,
    cutoff_utc: datetime,
    record: MatchRecord,
    trust_policy: ResultSourceTrustPolicy,
) -> VerifiedObservationIngestion:
    """Bridge one authenticated prospective payload into the revision ledger.

    The caller supplies the normalized record, but its canonical fixture,
    provider source, and score must exactly match the signed payload and the
    reviewed binding. Passing this gate still does not establish training
    eligibility or prove that the provider's result is factually true.
    """
    from omegaplus_engine.data.verified_result_binding_gate import (
        verify_prospective_result_binding,
    )

    gate = verify_prospective_result_binding(
        ledger=poll_ledger,
        registry=binding_registry,
        provider_id=provider_id,
        requested_provider_fixture_id=provider_fixture_id,
        returned_provider_fixture_id=provider_fixture_id,
        verified_payload=verified_payload,
        cutoff_utc=cutoff_utc,
    )
    if not gate.gate_passed:
        return VerifiedObservationIngestion(gate, None, gate.reason_code)
    try:
        payload = json.loads(verified_payload.raw_body)
        score = payload["score"]
        home_goals, away_goals = score["home"], score["away"]
    except (TypeError, UnicodeDecodeError, json.JSONDecodeError, KeyError):
        return VerifiedObservationIngestion(gate, None, "signed_payload_score_missing")
    if (
        isinstance(home_goals, bool) or not isinstance(home_goals, int) or home_goals < 0
        or isinstance(away_goals, bool) or not isinstance(away_goals, int) or away_goals < 0
    ):
        return VerifiedObservationIngestion(gate, None, "signed_payload_score_invalid")
    if not isinstance(record, MatchRecord):
        return VerifiedObservationIngestion(gate, None, "normalized_match_record_invalid")
    if record.match_id != gate.canonical_fixture_id:
        return VerifiedObservationIngestion(gate, None, "canonical_fixture_record_mismatch")
    try:
        normalized_retrieved_at = _utc(record.retrieved_at_utc, "retrieved_at_utc")
    except (TypeError, ValueError):
        return VerifiedObservationIngestion(gate, None, "normalized_retrieval_timestamp_invalid")
    if (
        gate.observed_response_received_at_utc is None
        or normalized_retrieved_at != gate.observed_response_received_at_utc
    ):
        return VerifiedObservationIngestion(
            gate, None, "normalized_retrieval_timestamp_poll_mismatch"
        )
    if record.source != provider_id:
        return VerifiedObservationIngestion(gate, None, "provider_source_record_mismatch")
    # A signed provider fixture ID alone does not authenticate the normalized
    # teams, competition or kickoff. Require those identity claims in the same
    # signed body before allowing them into cross-source identity consensus.
    try:
        signed_kickoff = datetime.fromisoformat(
            payload["kickoff_utc"].replace("Z", "+00:00")
        )
        if signed_kickoff.tzinfo is None or signed_kickoff.utcoffset() is None:
            raise ValueError("signed kickoff must be timezone-aware")
        signed_kickoff = _utc(signed_kickoff, "signed kickoff")
    except (KeyError, TypeError, ValueError, AttributeError):
        return VerifiedObservationIngestion(gate, None, "signed_payload_fixture_identity_missing_or_invalid")
    signed_identity = (
        payload.get("competition"), payload.get("home_team"),
        payload.get("away_team"), signed_kickoff,
    )
    try:
        record_identity = (
            record.competition.strip(), record.home_team.strip(),
            record.away_team.strip(), _utc(record.kickoff_utc, "kickoff_utc"),
        )
    except (AttributeError, TypeError, ValueError):
        return VerifiedObservationIngestion(gate, None, "normalized_fixture_identity_invalid")
    if any(not isinstance(value, str) or not value.strip() for value in signed_identity[:3]):
        return VerifiedObservationIngestion(gate, None, "signed_payload_fixture_identity_missing_or_invalid")
    normalized_signed_identity = (
        signed_identity[0].strip(), signed_identity[1].strip(),
        signed_identity[2].strip(), signed_identity[3],
    )
    if record_identity != normalized_signed_identity:
        return VerifiedObservationIngestion(gate, None, "signed_payload_fixture_identity_record_mismatch")
    if (
        isinstance(record.home_goals, bool) or not isinstance(record.home_goals, int)
        or isinstance(record.away_goals, bool) or not isinstance(record.away_goals, int)
        or (record.home_goals, record.away_goals) != (home_goals, away_goals)
    ):
        return VerifiedObservationIngestion(gate, None, "signed_payload_score_record_mismatch")
    receipt = consensus_ledger.append(record, trust_policy)
    return VerifiedObservationIngestion(gate, receipt, "verified_observation_appended")
