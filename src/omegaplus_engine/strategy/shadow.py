"""Append-only paired prospective shadow forecasts and settlements."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import math
import re
from pathlib import Path
import sqlite3
import threading
from typing import Mapping

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.results_verification import (
    ResultSourceTrustPolicy,
    reconcile_result_sources,
)
from omegaplus_engine.strategy.contracts import StrategyCandidate
from omegaplus_engine.strategy.promotion import ProspectiveShadowEvidence


def _utc(value: datetime, name: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")
    return value.astimezone(timezone.utc)


def _fingerprint(value: str, name: str) -> str:
    if not isinstance(value, str) or not value.startswith("sha256:") or len(value) != 71:
        raise ValueError(f"{name} must be a SHA-256 fingerprint")
    try:
        int(value[7:], 16)
    except ValueError as exc:
        raise ValueError(f"{name} must be a SHA-256 fingerprint") from exc
    return value


def _json(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _sha(value: object) -> str:
    return "sha256:" + hashlib.sha256(_json(value).encode("utf-8")).hexdigest()


def _calibration(probabilities: list[float], outcomes: list[int], bins: int = 10) -> tuple[float, float]:
    if not probabilities:
        raise ValueError("calibration requires at least one settled forecast")
    groups: list[list[tuple[float, int]]] = [[] for _ in range(bins)]
    for probability, outcome in zip(probabilities, outcomes):
        index = min(int(probability * bins), bins - 1)
        groups[index].append((probability, outcome))
    total = len(probabilities)
    weighted_error = 0.0
    maximum_error = 0.0
    for group in groups:
        if not group:
            continue
        predicted = sum(item[0] for item in group) / len(group)
        observed = sum(item[1] for item in group) / len(group)
        error = abs(predicted - observed)
        weighted_error += len(group) / total * error
        maximum_error = max(maximum_error, error)
    return weighted_error, maximum_error


def _scores(probabilities: list[float], outcomes: list[int]) -> dict:
    if not probabilities:
        raise ValueError("scoring requires at least one settled forecast")
    epsilon = 1e-15
    brier = sum((p - y) ** 2 for p, y in zip(probabilities, outcomes)) / len(outcomes)
    log_loss = -sum(
        y * math.log(max(p, epsilon)) + (1 - y) * math.log(max(1 - p, epsilon))
        for p, y in zip(probabilities, outcomes)
    ) / len(outcomes)
    return {"brier_score": brier, "log_loss": log_loss}


class ShadowForecastLedger:
    """Immutable paired candidate/champion forecasts with one settlement per fixture.

    This ledger records forecast-time evidence. It does not fetch results or
    certify their source; settlement provenance must be supplied by a trusted
    upstream results process.
    """

    def __init__(self, database: str | Path = ":memory:") -> None:
        self._connection = sqlite3.connect(
            str(database), check_same_thread=False, isolation_level=None,
        )
        self._connection.row_factory = sqlite3.Row
        self._connection.execute("PRAGMA foreign_keys = ON")
        self._lock = threading.RLock()
        self._connection.executescript("""
            CREATE TABLE IF NOT EXISTS shadow_forecasts (
                market_id TEXT NOT NULL,
                candidate_id TEXT NOT NULL,
                match_id TEXT NOT NULL,
                benchmark_id TEXT NOT NULL,
                competition TEXT NOT NULL,
                home_team TEXT NOT NULL,
                away_team TEXT NOT NULL,
                kickoff_utc TEXT NOT NULL,
                forecast_at_utc TEXT NOT NULL,
                candidate_frozen_at_utc TEXT NOT NULL,
                research_dataset_fingerprint TEXT NOT NULL,
                candidate_artifact_fingerprint TEXT NOT NULL,
                benchmark_artifact_fingerprint TEXT NOT NULL,
                candidate_probability REAL NOT NULL CHECK(candidate_probability >= 0 AND candidate_probability <= 1),
                benchmark_probability REAL NOT NULL CHECK(benchmark_probability >= 0 AND benchmark_probability <= 1),
                payload_json TEXT NOT NULL,
                forecast_fingerprint TEXT NOT NULL,
                PRIMARY KEY(market_id, candidate_id, match_id)
            );
            CREATE INDEX IF NOT EXISTS idx_shadow_forecasts_candidate_time
                ON shadow_forecasts(market_id, candidate_id, forecast_at_utc);
            CREATE TABLE IF NOT EXISTS shadow_settlements (
                market_id TEXT NOT NULL,
                candidate_id TEXT NOT NULL,
                match_id TEXT NOT NULL,
                outcome INTEGER NOT NULL CHECK(outcome IN (0, 1)),
                source_provenance TEXT NOT NULL,
                settled_at_utc TEXT NOT NULL,
                retrieved_at_utc TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                settlement_fingerprint TEXT NOT NULL,
                PRIMARY KEY(market_id, candidate_id, match_id),
                FOREIGN KEY(market_id, candidate_id, match_id)
                    REFERENCES shadow_forecasts(market_id, candidate_id, match_id)
            );
            CREATE INDEX IF NOT EXISTS idx_shadow_settlements_candidate_time
                ON shadow_settlements(market_id, candidate_id, settled_at_utc);
            CREATE TRIGGER IF NOT EXISTS shadow_forecasts_no_update
                BEFORE UPDATE ON shadow_forecasts
                BEGIN SELECT RAISE(ABORT, 'shadow forecasts are immutable'); END;
            CREATE TRIGGER IF NOT EXISTS shadow_forecasts_no_delete
                BEFORE DELETE ON shadow_forecasts
                BEGIN SELECT RAISE(ABORT, 'shadow forecasts are immutable'); END;
            CREATE TRIGGER IF NOT EXISTS shadow_settlements_no_update
                BEFORE UPDATE ON shadow_settlements
                BEGIN SELECT RAISE(ABORT, 'shadow settlements are immutable'); END;
            CREATE TRIGGER IF NOT EXISTS shadow_settlements_no_delete
                BEFORE DELETE ON shadow_settlements
                BEGIN SELECT RAISE(ABORT, 'shadow settlements are immutable'); END;
        """)

    def close(self) -> None:
        with self._lock:
            self._connection.close()

    def record_paired_forecast(
        self,
        candidate: StrategyCandidate,
        benchmark: StrategyCandidate,
        *,
        match_id: str,
        competition: str,
        home_team: str,
        away_team: str,
        kickoff_utc: datetime,
        forecast_at_utc: datetime,
        candidate_frozen_at_utc: datetime,
        research_dataset_fingerprint: str,
        candidate_probability: float,
        benchmark_probability: float,
    ) -> dict:
        if not isinstance(candidate, StrategyCandidate) or not isinstance(benchmark, StrategyCandidate):
            raise ValueError("candidate and benchmark must be StrategyCandidate values")
        if candidate.market_id != benchmark.market_id:
            raise ValueError("candidate and benchmark must use the same market")
        if candidate.candidate_id == benchmark.candidate_id:
            raise ValueError("candidate and benchmark must be distinct strategies")
        for name, value in (("match_id", match_id), ("competition", competition), ("home_team", home_team), ("away_team", away_team)):
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be non-empty")
        kickoff = _utc(kickoff_utc, "kickoff_utc")
        forecast_at = _utc(forecast_at_utc, "forecast_at_utc")
        frozen = _utc(candidate_frozen_at_utc, "candidate_frozen_at_utc")
        if frozen > forecast_at:
            raise ValueError("candidate must be frozen before its first shadow forecast")
        if forecast_at >= kickoff:
            raise ValueError("shadow forecast must be recorded before fixture kickoff")
        research_fp = _fingerprint(research_dataset_fingerprint, "research_dataset_fingerprint")
        for name, value in (
            ("candidate_probability", candidate_probability),
            ("benchmark_probability", benchmark_probability),
        ):
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not 0 <= value <= 1:
                raise ValueError(f"{name} must be finite and within [0, 1]")
        payload = {
            "market_id": candidate.market_id,
            "candidate_id": candidate.candidate_id,
            "match_id": match_id.strip(),
            "benchmark_id": benchmark.candidate_id,
            "competition": competition.strip(),
            "home_team": home_team.strip(),
            "away_team": away_team.strip(),
            "kickoff_utc": kickoff.isoformat().replace("+00:00", "Z"),
            "forecast_at_utc": forecast_at.isoformat().replace("+00:00", "Z"),
            "candidate_frozen_at_utc": frozen.isoformat().replace("+00:00", "Z"),
            "research_dataset_fingerprint": research_fp,
            "candidate_artifact_fingerprint": candidate.artifact_fingerprint,
            "benchmark_artifact_fingerprint": benchmark.artifact_fingerprint,
            "candidate_probability": float(candidate_probability),
            "benchmark_probability": float(benchmark_probability),
        }
        encoded = _json(payload)
        fingerprint = _sha(payload)
        with self._lock:
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                existing = self._connection.execute(
                    "SELECT payload_json, forecast_fingerprint FROM shadow_forecasts "
                    "WHERE market_id = ? AND candidate_id = ? AND match_id = ?",
                    (candidate.market_id, candidate.candidate_id, match_id.strip()),
                ).fetchone()
                if existing is not None:
                    if existing["payload_json"] != encoded:
                        raise ValueError("fixture already has a conflicting candidate shadow forecast")
                    self._connection.execute("COMMIT")
                    return {
                        "forecast_fingerprint": existing["forecast_fingerprint"],
                        "status": "existing_forecast_reused",
                        "match_id": match_id.strip(),
                    }
                prior = self._connection.execute(
                    "SELECT benchmark_id, candidate_artifact_fingerprint, benchmark_artifact_fingerprint, "
                    "candidate_frozen_at_utc, research_dataset_fingerprint "
                    "FROM shadow_forecasts WHERE market_id = ? AND candidate_id = ? LIMIT 1",
                    (candidate.market_id, candidate.candidate_id),
                ).fetchone()
                if prior is not None:
                    expected = (
                        payload["benchmark_id"], payload["candidate_artifact_fingerprint"],
                        payload["benchmark_artifact_fingerprint"], payload["candidate_frozen_at_utc"],
                        payload["research_dataset_fingerprint"],
                    )
                    actual = (
                        prior["benchmark_id"], prior["candidate_artifact_fingerprint"],
                        prior["benchmark_artifact_fingerprint"], prior["candidate_frozen_at_utc"],
                        prior["research_dataset_fingerprint"],
                    )
                    if actual != expected:
                        raise ValueError("candidate shadow cohort cannot mix benchmark, artifact, freeze time or research dataset")
                self._connection.execute(
                    "INSERT INTO shadow_forecasts VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        payload["market_id"], payload["candidate_id"], payload["match_id"],
                        payload["benchmark_id"], payload["competition"], payload["home_team"], payload["away_team"], payload["kickoff_utc"],
                        payload["forecast_at_utc"], payload["candidate_frozen_at_utc"],
                        payload["research_dataset_fingerprint"], payload["candidate_artifact_fingerprint"],
                        payload["benchmark_artifact_fingerprint"], payload["candidate_probability"],
                        payload["benchmark_probability"], encoded, fingerprint,
                    ),
                )
                self._connection.execute("COMMIT")
                return {
                    "forecast_fingerprint": fingerprint,
                    "status": "forecast_recorded",
                    "match_id": match_id.strip(),
                }
            except Exception:
                self._connection.execute("ROLLBACK")
                raise

    def settle_fixture(
        self,
        market_id: str,
        candidate_id: str,
        match_id: str,
        *,
        outcome: bool | int,
        source_provenance: str,
        settled_at_utc: datetime,
        retrieved_at_utc: datetime,
    ) -> dict:
        for name, value in (("market_id", market_id), ("candidate_id", candidate_id), ("match_id", match_id)):
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be non-empty")
        if isinstance(outcome, bool):
            normalized_outcome = int(outcome)
        elif isinstance(outcome, int) and outcome in (0, 1):
            normalized_outcome = outcome
        else:
            raise ValueError("outcome must be a boolean or binary integer")
        if not isinstance(source_provenance, str) or not source_provenance.strip():
            raise ValueError("source_provenance must be non-empty")
        settled = _utc(settled_at_utc, "settled_at_utc")
        retrieved = _utc(retrieved_at_utc, "retrieved_at_utc")
        if retrieved < settled:
            raise ValueError("result retrieval cannot precede settlement time")
        with self._lock:
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                forecast = self._connection.execute(
                    "SELECT kickoff_utc FROM shadow_forecasts "
                    "WHERE market_id = ? AND candidate_id = ? AND match_id = ?",
                    (market_id.strip(), candidate_id.strip(), match_id.strip()),
                ).fetchone()
                if forecast is None:
                    raise KeyError("no prospective shadow forecast exists for this fixture")
                kickoff = datetime.fromisoformat(forecast["kickoff_utc"].replace("Z", "+00:00"))
                if settled < kickoff.astimezone(timezone.utc):
                    raise ValueError("fixture cannot be settled before kickoff")
                payload = {
                    "market_id": market_id.strip(),
                    "candidate_id": candidate_id.strip(),
                    "match_id": match_id.strip(),
                    "outcome": normalized_outcome,
                    "source_provenance": source_provenance.strip(),
                    "settled_at_utc": settled.isoformat().replace("+00:00", "Z"),
                    "retrieved_at_utc": retrieved.isoformat().replace("+00:00", "Z"),
                }
                encoded = _json(payload)
                fingerprint = _sha(payload)
                existing = self._connection.execute(
                    "SELECT payload_json, settlement_fingerprint FROM shadow_settlements "
                    "WHERE market_id = ? AND candidate_id = ? AND match_id = ?",
                    (payload["market_id"], payload["candidate_id"], payload["match_id"]),
                ).fetchone()
                if existing is not None:
                    if existing["payload_json"] != encoded:
                        raise ValueError("fixture already has a conflicting shadow settlement")
                    self._connection.execute("COMMIT")
                    return {"settlement_fingerprint": existing["settlement_fingerprint"], "status": "existing_settlement_reused"}
                self._connection.execute(
                    "INSERT INTO shadow_settlements VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        payload["market_id"], payload["candidate_id"], payload["match_id"],
                        payload["outcome"], payload["source_provenance"], payload["settled_at_utc"],
                        payload["retrieved_at_utc"], encoded, fingerprint,
                    ),
                )
                self._connection.execute("COMMIT")
                return {"settlement_fingerprint": fingerprint, "status": "settlement_recorded"}
            except Exception:
                self._connection.execute("ROLLBACK")
                raise

    def settle_from_verified_consensus(
        self,
        market_id: str,
        candidate_id: str,
        consensus: object,
    ) -> dict:
        """Settle only from a result consensus produced by the reconciliation layer.

        This enforces the application boundary and preserves the consensus
        fingerprint and contributing source IDs in settlement provenance.
        It does not replace authentication inside the provider adapters.
        """
        from omegaplus_engine.data.results_verification import VerifiedResultConsensus

        if not isinstance(consensus, VerifiedResultConsensus):
            raise ValueError("consensus must be a VerifiedResultConsensus")
        if not isinstance(consensus.match_record, MatchRecord):
            raise ValueError("consensus match_record must be a MatchRecord")
        fingerprint = consensus.consensus_fingerprint
        if (
            not isinstance(fingerprint, str)
            or re.fullmatch(r"sha256:[0-9a-f]{64}", fingerprint) is None
            or not isinstance(consensus.policy_version, str)
            or not consensus.policy_version.strip()
            or consensus.policy_version != consensus.policy_version.strip()
            or not isinstance(consensus.source_ids, tuple)
            or len(consensus.source_ids) < 2
            or any(not isinstance(source, str) or not source.strip()
                   or source != source.strip() for source in consensus.source_ids)
            or len(set(consensus.source_ids)) != len(consensus.source_ids)
            or tuple(sorted(consensus.source_ids)) != consensus.source_ids
        ):
            raise ValueError("consensus provenance metadata is invalid")
        expected_source = f"consensus:{fingerprint}"
        if consensus.match_record.source != expected_source:
            raise ValueError("consensus record fingerprint does not match its provenance metadata")
        provenance = json.dumps(
            {
                "consensus_fingerprint": consensus.consensus_fingerprint,
                "policy_version": consensus.policy_version,
                "source_ids": list(consensus.source_ids),
                "evidence_records": [
                    {
                        "source_id": record.source,
                        "match_id": record.match_id,
                        "competition": record.competition,
                        "home_team": record.home_team,
                        "away_team": record.away_team,
                        "kickoff_utc": _utc(record.kickoff_utc, "evidence kickoff").isoformat(),
                        "home_goals": record.home_goals,
                        "away_goals": record.away_goals,
                        "retrieved_at_utc": _utc(record.retrieved_at_utc, "evidence retrieval").isoformat(),
                    }
                    for record in consensus.evidence_records
                ],
            },
            sort_keys=True,
            separators=(",", ":"),
        )
        return self.settle_from_match_record(
            market_id,
            candidate_id,
            MatchRecord(
                match_id=consensus.match_record.match_id,
                kickoff_utc=consensus.match_record.kickoff_utc,
                competition=consensus.match_record.competition,
                home_team=consensus.match_record.home_team,
                away_team=consensus.match_record.away_team,
                home_goals=consensus.match_record.home_goals,
                away_goals=consensus.match_record.away_goals,
                source=f"verified-consensus:{provenance}",
                retrieved_at_utc=consensus.match_record.retrieved_at_utc,
            ),
        )

    def settle_from_match_record(
        self,
        market_id: str,
        candidate_id: str,
        match: MatchRecord,
    ) -> dict:
        """Settle from a canonical full-time MatchRecord matching the frozen fixture.

        This validates record structure and fixture identity, then derives the
        Over 2.5 outcome from the score. The record's retrieval timestamp is
        used as the settlement-observation time. It does not authenticate the
        provider or prove that the source is official; that trust decision
        belongs to the upstream ingestion/provenance layer.
        """
        if not isinstance(match, MatchRecord):
            raise ValueError("match must be a canonical MatchRecord")
        for name in ("match_id", "competition", "home_team", "away_team", "source"):
            value = getattr(match, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"match.{name} must be non-empty")
        for name in ("home_goals", "away_goals"):
            value = getattr(match, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"match.{name} must be a non-negative integer")
        kickoff = _utc(match.kickoff_utc, "match.kickoff_utc")
        retrieved = _utc(match.retrieved_at_utc, "match.retrieved_at_utc")
        if retrieved < kickoff:
            raise ValueError("result record cannot be retrieved before fixture kickoff")
        with self._lock:
            forecast = self._connection.execute(
                "SELECT competition, home_team, away_team, kickoff_utc FROM shadow_forecasts "
                "WHERE market_id = ? AND candidate_id = ? AND match_id = ?",
                (market_id.strip(), candidate_id.strip(), match.match_id.strip()),
            ).fetchone()
        if forecast is None:
            raise KeyError("no prospective shadow forecast exists for this fixture")
        expected_kickoff = datetime.fromisoformat(forecast["kickoff_utc"].replace("Z", "+00:00"))
        if (
            forecast["competition"] != match.competition.strip()
            or forecast["home_team"] != match.home_team.strip()
            or forecast["away_team"] != match.away_team.strip()
            or expected_kickoff != kickoff
        ):
            raise ValueError("result record fixture identity does not match the frozen shadow forecast")
        return self.settle_fixture(
            market_id,
            candidate_id,
            match.match_id,
            outcome=match.over_2_5,
            source_provenance=match.source,
            settled_at_utc=retrieved,
            retrieved_at_utc=retrieved,
        )

    def audit_settlement_integrity(self, market_id: str, candidate_id: str) -> dict:
        """Recompute persisted forecast/settlement hashes and cross-check row identity.

        This detects accidental or direct-database tampering; hashes are not
        signatures and do not authenticate the upstream result provider.
        """
        if not isinstance(market_id, str) or not market_id.strip():
            raise ValueError("market_id must be non-empty")
        if not isinstance(candidate_id, str) or not candidate_id.strip():
            raise ValueError("candidate_id must be non-empty")
        with self._lock:
            forecasts = self._connection.execute(
                "SELECT * FROM shadow_forecasts WHERE market_id=? AND candidate_id=? ORDER BY match_id",
                (market_id.strip(), candidate_id.strip()),
            ).fetchall()
            settlements = self._connection.execute(
                "SELECT * FROM shadow_settlements WHERE market_id=? AND candidate_id=? ORDER BY match_id",
                (market_id.strip(), candidate_id.strip()),
            ).fetchall()
        errors: list[dict] = []
        forecast_ids = set()
        for row in forecasts:
            key = row["match_id"]
            forecast_ids.add(key)
            try:
                payload = json.loads(row["payload_json"])
                if not isinstance(payload, dict) or _json(payload) != row["payload_json"]:
                    raise ValueError("forecast payload is not canonical JSON")
                if _sha(payload) != row["forecast_fingerprint"]:
                    raise ValueError("forecast fingerprint mismatch")
                expected = {
                    "market_id": row["market_id"], "candidate_id": row["candidate_id"],
                    "match_id": row["match_id"], "benchmark_id": row["benchmark_id"],
                    "competition": row["competition"], "home_team": row["home_team"],
                    "away_team": row["away_team"], "kickoff_utc": row["kickoff_utc"],
                    "forecast_at_utc": row["forecast_at_utc"],
                    "candidate_frozen_at_utc": row["candidate_frozen_at_utc"],
                    "research_dataset_fingerprint": row["research_dataset_fingerprint"],
                    "candidate_artifact_fingerprint": row["candidate_artifact_fingerprint"],
                    "benchmark_artifact_fingerprint": row["benchmark_artifact_fingerprint"],
                    "candidate_probability": row["candidate_probability"],
                    "benchmark_probability": row["benchmark_probability"],
                }
                if payload != expected:
                    raise ValueError("forecast columns do not match payload")
            except (TypeError, ValueError, json.JSONDecodeError) as exc:
                errors.append({"match_id": key, "record": "forecast", "error": str(exc)})
        settlement_ids = set()
        for row in settlements:
            key = row["match_id"]
            settlement_ids.add(key)
            try:
                payload = json.loads(row["payload_json"])
                if not isinstance(payload, dict) or _json(payload) != row["payload_json"]:
                    raise ValueError("settlement payload is not canonical JSON")
                if _sha(payload) != row["settlement_fingerprint"]:
                    raise ValueError("settlement fingerprint mismatch")
                expected = {
                    "market_id": row["market_id"], "candidate_id": row["candidate_id"],
                    "match_id": row["match_id"], "outcome": row["outcome"],
                    "source_provenance": row["source_provenance"],
                    "settled_at_utc": row["settled_at_utc"],
                    "retrieved_at_utc": row["retrieved_at_utc"],
                }
                if payload != expected:
                    raise ValueError("settlement columns do not match payload")
                if key not in forecast_ids:
                    raise ValueError("settlement has no matching forecast")
                if row["outcome"] not in (0, 1):
                    raise ValueError("settlement outcome is not binary")
                settled = datetime.fromisoformat(row["settled_at_utc"].replace("Z", "+00:00"))
                retrieved = datetime.fromisoformat(row["retrieved_at_utc"].replace("Z", "+00:00"))
                if retrieved < settled:
                    raise ValueError("retrieval timestamp precedes settlement timestamp")
                if row["source_provenance"].startswith("verified-consensus:"):
                    raw_provenance = row["source_provenance"][len("verified-consensus:"):]
                    provenance = json.loads(raw_provenance)
                    if not isinstance(provenance, dict) or _json(provenance) != raw_provenance:
                        raise ValueError("verified consensus provenance is not canonical JSON")
                    records = provenance.get("evidence_records")
                    source_ids = provenance.get("source_ids")
                    policy_version = provenance.get("policy_version")
                    if not isinstance(records, list) or len(records) < 2:
                        raise ValueError("verified consensus evidence snapshot is incomplete")
                    if (
                        not isinstance(source_ids, list)
                        or len(source_ids) < 2
                        or any(not isinstance(source, str) or not source.strip() for source in source_ids)
                        or source_ids != sorted(set(source_ids))
                    ):
                        raise ValueError("verified consensus source IDs are invalid")
                    if not isinstance(policy_version, str) or not policy_version.strip():
                        raise ValueError("verified consensus policy version is missing")
                    evidence_records = []
                    for index, item in enumerate(records):
                        if not isinstance(item, dict):
                            raise ValueError(f"verified consensus evidence record {index} is invalid")
                        source_id = item.get("source_id")
                        if not isinstance(source_id, str) or not source_id.strip():
                            raise ValueError(f"verified consensus evidence record {index} has no source ID")
                        home_goals = item.get("home_goals")
                        away_goals = item.get("away_goals")
                        for name, value in (("home_goals", home_goals), ("away_goals", away_goals)):
                            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                                raise ValueError(f"verified consensus evidence {name} is invalid")
                        evidence_records.append(MatchRecord(
                            match_id=item["match_id"],
                            competition=item["competition"],
                            home_team=item["home_team"],
                            away_team=item["away_team"],
                            kickoff_utc=datetime.fromisoformat(
                                item["kickoff_utc"].replace("Z", "+00:00")
                            ),
                            home_goals=home_goals,
                            away_goals=away_goals,
                            source=source_id,
                            retrieved_at_utc=datetime.fromisoformat(
                                item["retrieved_at_utc"].replace("Z", "+00:00")
                            ),
                        ))
                    if sorted(record.source for record in evidence_records) != source_ids:
                        raise ValueError("verified consensus source IDs do not match evidence")
                    policy = ResultSourceTrustPolicy(
                        trusted_source_ids=frozenset(source_ids),
                        minimum_independent_sources=2,
                        policy_version=policy_version,
                    )
                    consensus = reconcile_result_sources(evidence_records, policy)
                    if provenance.get("consensus_fingerprint") != consensus.consensus_fingerprint:
                        raise ValueError("verified consensus fingerprint does not match reconstructed evidence")
                    canonical = consensus.match_record
                    forecast = next(item for item in forecasts if item["match_id"] == key)
                    expected_kickoff = datetime.fromisoformat(
                        forecast["kickoff_utc"].replace("Z", "+00:00")
                    )
                    if (
                        canonical.match_id != key
                        or canonical.competition != forecast["competition"]
                        or canonical.home_team != forecast["home_team"]
                        or canonical.away_team != forecast["away_team"]
                        or canonical.kickoff_utc != expected_kickoff
                    ):
                        raise ValueError("verified consensus fixture does not match frozen forecast")
                    if (canonical.home_goals + canonical.away_goals >= 3) != bool(row["outcome"]):
                        raise ValueError("settlement outcome does not match reconstructed consensus score")
            except (TypeError, ValueError, KeyError, AttributeError, OverflowError, json.JSONDecodeError) as exc:
                errors.append({"match_id": key, "record": "settlement", "error": str(exc)})
        return {
            "market_id": market_id.strip(), "candidate_id": candidate_id.strip(),
            "forecast_count": len(forecasts), "settlement_count": len(settlements),
            "valid": not errors, "errors": errors,
        }

    def build_evidence(
        self,
        market_id: str,
        candidate_id: str,
        *,
        benchmark_id: str | None = None,
    ) -> dict:
        if not isinstance(market_id, str) or not market_id.strip():
            raise ValueError("market_id must be non-empty")
        if not isinstance(candidate_id, str) or not candidate_id.strip():
            raise ValueError("candidate_id must be non-empty")
        with self._lock:
            forecasts = self._connection.execute(
                "SELECT * FROM shadow_forecasts WHERE market_id = ? AND candidate_id = ? "
                "ORDER BY kickoff_utc, match_id",
                (market_id.strip(), candidate_id.strip()),
            ).fetchall()
            if not forecasts:
                raise LookupError("no shadow forecasts are registered for this candidate")
            settlements = self._connection.execute(
                "SELECT * FROM shadow_settlements WHERE market_id = ? AND candidate_id = ? "
                "ORDER BY settled_at_utc, match_id",
                (market_id.strip(), candidate_id.strip()),
            ).fetchall()
        forecast_rows = [dict(row) for row in forecasts]
        settlement_rows = [dict(row) for row in settlements]
        first = forecast_rows[0]
        benchmark_ids = {row["benchmark_id"] for row in forecast_rows}
        if len(benchmark_ids) != 1:
            raise ValueError("shadow forecast cohort contains multiple benchmark identities")
        actual_benchmark = next(iter(benchmark_ids))
        if benchmark_id is not None and benchmark_id != actual_benchmark:
            raise ValueError("requested benchmark does not match registered shadow forecasts")
        if not settlement_rows:
            raise ValueError("at least one settled shadow forecast is required to build evidence")
        by_match = {row["match_id"]: row for row in forecast_rows}
        settled_ids = [row["match_id"] for row in settlement_rows]
        if any(match_id not in by_match for match_id in settled_ids):
            raise ValueError("settlement references a fixture outside the forecast cohort")
        probabilities = [by_match[row["match_id"]]["candidate_probability"] for row in settlement_rows]
        benchmark_probabilities = [by_match[row["match_id"]]["benchmark_probability"] for row in settlement_rows]
        outcomes = [row["outcome"] for row in settlement_rows]
        ece, mce = _calibration(probabilities, outcomes)
        candidate_scores = _scores(probabilities, outcomes)
        benchmark_scores = _scores(benchmark_probabilities, outcomes)
        forecast_payload = [
            {
                key: row[key] for key in (
                    "market_id", "candidate_id", "match_id", "benchmark_id",
                    "competition", "home_team", "away_team", "kickoff_utc", "forecast_at_utc",
                    "candidate_frozen_at_utc", "research_dataset_fingerprint",
                    "candidate_artifact_fingerprint", "benchmark_artifact_fingerprint",
                    "candidate_probability", "benchmark_probability",
                )
            }
            for row in forecast_rows
        ]
        forecast_dataset_fingerprint = _sha(forecast_payload)
        evidence_payload = {
            "forecast_dataset_fingerprint": forecast_dataset_fingerprint,
            "settlements": [
                {key: row[key] for key in ("match_id", "outcome", "source_provenance", "settled_at_utc", "retrieved_at_utc", "settlement_fingerprint")}
                for row in settlement_rows
            ],
            "expected_calibration_error": ece,
            "maximum_calibration_error": mce,
            "candidate_scores": candidate_scores,
            "benchmark_scores": benchmark_scores,
        }
        evidence_fingerprint = _sha(evidence_payload)
        research_fingerprints = {row["research_dataset_fingerprint"] for row in forecast_rows}
        candidate_fingerprints = {row["candidate_artifact_fingerprint"] for row in forecast_rows}
        freeze_times = {row["candidate_frozen_at_utc"] for row in forecast_rows}
        if len(research_fingerprints) != 1 or len(candidate_fingerprints) != 1 or len(freeze_times) != 1:
            raise ValueError("shadow forecast cohort mixes research datasets, candidate artifacts or freeze times")
        research_dataset_fingerprint = next(iter(research_fingerprints))
        candidate_artifact_fingerprint = next(iter(candidate_fingerprints))
        frozen_at = datetime.fromisoformat(next(iter(freeze_times)).replace("Z", "+00:00"))
        first_forecast = min(datetime.fromisoformat(row["forecast_at_utc"].replace("Z", "+00:00")) for row in forecast_rows)
        last_settled = max(datetime.fromisoformat(row["settled_at_utc"].replace("Z", "+00:00")) for row in settlement_rows)
        evidence = ProspectiveShadowEvidence(
            candidate_id=candidate_id.strip(),
            candidate_artifact_fingerprint=candidate_artifact_fingerprint,
            market_id=market_id.strip(),
            benchmark_id=actual_benchmark,
            evidence_fingerprint=evidence_fingerprint,
            forecast_dataset_fingerprint=forecast_dataset_fingerprint,
            research_dataset_fingerprint=research_dataset_fingerprint,
            forecast_count=len(forecast_rows),
            settled_count=len(settlement_rows),
            expected_calibration_error=ece,
            maximum_calibration_error=mce,
            candidate_frozen_at_utc=frozen_at,
            first_forecast_at_utc=first_forecast,
            last_settled_at_utc=last_settled,
            prospective=True,
            immutable=True,
        )
        return {
            "evidence": evidence,
            "forecast_fixture_ids": tuple(row["match_id"] for row in forecast_rows),
            "settled_fixture_ids": tuple(row["match_id"] for row in settlement_rows),
            "candidate_scores": candidate_scores,
            "benchmark_scores": benchmark_scores,
            "brier_score_delta": candidate_scores["brier_score"] - benchmark_scores["brier_score"],
            "log_loss_delta": candidate_scores["log_loss"] - benchmark_scores["log_loss"],
            "forecast_dataset_fingerprint": forecast_dataset_fingerprint,
            "evidence_fingerprint": evidence_fingerprint,
        }

    def build_health_window(
        self, market_id: str, candidate_id: str, *, benchmark_id: str,
        window_start_utc: datetime, window_end_utc: datetime,
        window_id: str | None = None, minimum_samples: int = 100,
        bootstrap_replicates: int = 2000, block_size: int = 5,
        confidence_level: float = 0.95,
    ):
        """Build paired block-bootstrap health evidence for this exact fixture window.

        Evidence fingerprints and deterministic seeds are scoped to the selected
        settled cohort. Positive loss differences mean the candidate is worse.
        """
        import random
        from omegaplus_engine.strategy.health import ChampionHealthWindow

        for name, value in (("minimum_samples", minimum_samples),
                            ("bootstrap_replicates", bootstrap_replicates),
                            ("block_size", block_size)):
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError(f"{name} must be a positive integer")
        if (isinstance(confidence_level, bool)
                or not isinstance(confidence_level, (int, float))
                or not math.isfinite(confidence_level)
                or not 0 < confidence_level < 1):
            raise ValueError("confidence_level must be finite and within (0, 1)")
        start_bound = _utc(window_start_utc, "window_start_utc")
        end_bound = _utc(window_end_utc, "window_end_utc")
        if end_bound <= start_bound:
            raise ValueError("health window must have positive duration")
        for name, value in (("market_id", market_id), ("candidate_id", candidate_id),
                            ("benchmark_id", benchmark_id)):
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be non-empty")
        if candidate_id.strip() == benchmark_id.strip():
            raise ValueError("candidate and benchmark must be distinct")

        # Reuse the cohort-level identity and settlement consistency checks.
        self.build_evidence(market_id, candidate_id, benchmark_id=benchmark_id)
        with self._lock:
            rows = self._connection.execute(
                """SELECT f.match_id, f.kickoff_utc, f.forecast_at_utc,
                          f.candidate_probability, f.benchmark_probability,
                          f.forecast_fingerprint, f.candidate_artifact_fingerprint,
                          f.benchmark_artifact_fingerprint,
                          s.outcome, s.source_provenance, s.settled_at_utc,
                          s.retrieved_at_utc, s.settlement_fingerprint
                   FROM shadow_forecasts f
                   JOIN shadow_settlements s
                     ON s.market_id=f.market_id AND s.candidate_id=f.candidate_id
                    AND s.match_id=f.match_id
                   WHERE f.market_id=? AND f.candidate_id=? AND f.benchmark_id=?
                     AND f.kickoff_utc>=? AND f.kickoff_utc<?
                   ORDER BY f.kickoff_utc, f.match_id""",
                (market_id.strip(), candidate_id.strip(), benchmark_id.strip(),
                 start_bound.isoformat().replace("+00:00", "Z"),
                 end_bound.isoformat().replace("+00:00", "Z")),
            ).fetchall()
        if len(rows) < minimum_samples:
            raise ValueError(
                f"health window requires at least {minimum_samples} settled paired fixtures; found {len(rows)}"
            )
        if len({row["match_id"] for row in rows}) != len(rows):
            raise ValueError("health window contains duplicate fixture identities")
        if block_size > len(rows):
            raise ValueError("block_size cannot exceed settled sample size")

        outcomes = [int(row["outcome"]) for row in rows]
        candidate_probs = [float(row["candidate_probability"]) for row in rows]
        benchmark_probs = [float(row["benchmark_probability"]) for row in rows]
        differences = []
        epsilon = 1e-15
        for cp, bp, outcome in zip(candidate_probs, benchmark_probs, outcomes):
            cp_brier, bp_brier = (cp - outcome) ** 2, (bp - outcome) ** 2
            cp_log = -(outcome * math.log(max(cp, epsilon))
                       + (1 - outcome) * math.log(max(1 - cp, epsilon)))
            bp_log = -(outcome * math.log(max(bp, epsilon))
                       + (1 - outcome) * math.log(max(1 - bp, epsilon)))
            differences.append((cp_brier - bp_brier, cp_log - bp_log))

        fixture_payload = [
            {key: row[key] for key in (
                "match_id", "kickoff_utc", "forecast_at_utc",
                "candidate_probability", "benchmark_probability",
                "forecast_fingerprint", "candidate_artifact_fingerprint",
                "benchmark_artifact_fingerprint", "outcome", "source_provenance",
                "settled_at_utc", "retrieved_at_utc", "settlement_fingerprint",
            )} for row in rows
        ]
        cohort_fingerprint = _sha({
            "market_id": market_id.strip(), "candidate_id": candidate_id.strip(),
            "benchmark_id": benchmark_id.strip(),
            "window_start_utc": start_bound.isoformat().replace("+00:00", "Z"),
            "window_end_utc": end_bound.isoformat().replace("+00:00", "Z"),
            "fixtures": fixture_payload,
        })
        bootstrap_config = {
            "cohort_fingerprint": cohort_fingerprint,
            "block_size": block_size, "replicates": bootstrap_replicates,
            "confidence_level": float(confidence_level),
        }
        rng = random.Random(int(cohort_fingerprint[7:23], 16))
        n = len(differences)
        blocks_needed = math.ceil(n / block_size)
        brier_samples, log_samples = [], []
        for _ in range(bootstrap_replicates):
            sample = []
            for _block in range(blocks_needed):
                block_start = rng.randrange(n)
                sample.extend(differences[(block_start + j) % n] for j in range(block_size))
            sample = sample[:n]
            brier_samples.append(sum(item[0] for item in sample) / n)
            log_samples.append(sum(item[1] for item in sample) / n)

        alpha = (1.0 - float(confidence_level)) / 2.0
        def percentile(values: list[float], probability: float) -> float:
            ordered = sorted(values)
            position = (len(ordered) - 1) * probability
            lower, upper = math.floor(position), math.ceil(position)
            if lower == upper:
                return ordered[lower]
            return ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower)

        ece, mce = _calibration(candidate_probs, outcomes)
        evidence_payload = {
            "cohort_fingerprint": cohort_fingerprint,
            "bootstrap": bootstrap_config,
            "brier_degradation_ci_lower": percentile(brier_samples, alpha),
            "log_loss_degradation_ci_lower": percentile(log_samples, alpha),
            "expected_calibration_error": ece, "maximum_calibration_error": mce,
        }
        fingerprint = _sha(evidence_payload)
        return ChampionHealthWindow(
            market_id=market_id.strip(), candidate_id=candidate_id.strip(),
            benchmark_candidate_id=benchmark_id.strip(),
            window_id=window_id or fingerprint[7:31],
            window_start_utc=start_bound, window_end_utc=end_bound,
            sample_size=n,
            brier_degradation_ci_lower=evidence_payload["brier_degradation_ci_lower"],
            log_loss_degradation_ci_lower=evidence_payload["log_loss_degradation_ci_lower"],
            expected_calibration_error=ece, maximum_calibration_error=mce,
            evidence_fingerprint=fingerprint,
        )

    def count_settled_forecasts(
        self,
        market_id: str,
        candidate_id: str,
        *,
        window_start_utc: datetime | None = None,
        window_end_utc: datetime | None = None,
    ) -> int:
        """Count settled observations, optionally within a kickoff-bounded window."""
        if not isinstance(market_id, str) or not market_id.strip():
            raise ValueError("market_id must be non-empty")
        if not isinstance(candidate_id, str) or not candidate_id.strip():
            raise ValueError("candidate_id must be non-empty")
        if (window_start_utc is None) != (window_end_utc is None):
            raise ValueError("both health window bounds must be supplied together")
        params = [market_id.strip(), candidate_id.strip()]
        query = (
            "SELECT COUNT(*) AS settled_count FROM shadow_settlements s "
            "JOIN shadow_forecasts f ON f.market_id=s.market_id "
            "AND f.candidate_id=s.candidate_id AND f.match_id=s.match_id "
            "WHERE s.market_id=? AND s.candidate_id=?"
        )
        if window_start_utc is not None:
            start = _utc(window_start_utc, "window_start_utc")
            end = _utc(window_end_utc, "window_end_utc")
            if end <= start:
                raise ValueError("health window must have positive duration")
            query += " AND f.kickoff_utc>=? AND f.kickoff_utc<?"
            params.extend((
                start.isoformat().replace("+00:00", "Z"),
                end.isoformat().replace("+00:00", "Z"),
            ))
        with self._lock:
            row = self._connection.execute(query, tuple(params)).fetchone()
        return int(row["settled_count"])

    def list_forecasts(self, market_id: str, candidate_id: str) -> list[dict]:
        with self._lock:
            rows = self._connection.execute(
                "SELECT * FROM shadow_forecasts WHERE market_id = ? AND candidate_id = ? "
                "ORDER BY kickoff_utc, match_id",
                (market_id, candidate_id),
            ).fetchall()
        return [
            {key: row[key] for key in (
                "market_id", "candidate_id", "match_id", "benchmark_id",
                "competition", "home_team", "away_team", "kickoff_utc", "forecast_at_utc",
                "candidate_frozen_at_utc", "research_dataset_fingerprint",
                "candidate_artifact_fingerprint", "benchmark_artifact_fingerprint",
                "candidate_probability", "benchmark_probability", "forecast_fingerprint",
            )}
            for row in rows
        ]
