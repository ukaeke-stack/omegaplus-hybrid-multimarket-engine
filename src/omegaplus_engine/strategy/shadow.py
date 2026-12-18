"""Append-only paired prospective shadow forecasts and settlements."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import sqlite3
import threading
from typing import Mapping

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.integrity_audit import (
    AuditEntry, AuditEvent, AuditEventType, IntegrityAuditLedger, ReviewDisposition,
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
            CREATE TABLE IF NOT EXISTS shadow_settlement_audit_entries (
                sequence INTEGER PRIMARY KEY CHECK(sequence > 0),
                event_id TEXT NOT NULL UNIQUE,
                event_json TEXT NOT NULL,
                previous_hash TEXT NOT NULL,
                entry_hash TEXT NOT NULL UNIQUE
            );
            CREATE TRIGGER IF NOT EXISTS shadow_settlement_audit_no_update
                BEFORE UPDATE ON shadow_settlement_audit_entries
                BEGIN SELECT RAISE(ABORT, 'settlement audit entries are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS shadow_settlement_audit_no_delete
                BEFORE DELETE ON shadow_settlement_audit_entries
                BEGIN SELECT RAISE(ABORT, 'settlement audit entries are append-only'); END;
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

    def settle_verified_match_record(
        self,
        market_id: str,
        candidate_id: str,
        match: MatchRecord,
        *,
        source_ids: tuple[str, ...],
        policy_version: str,
        consensus_fingerprint: str,
    ) -> dict:
        """Atomically persist a verified result settlement and its audit event.

        Both rows share this ledger's SQLite transaction. A retry is accepted
        only when the matching settlement and matching audit event already
        exist; partial legacy state fails closed.
        """
        if not isinstance(match, MatchRecord):
            raise TypeError("match must be a canonical MatchRecord")
        for name, value in (("market_id", market_id), ("candidate_id", candidate_id)):
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be non-empty")
        if not isinstance(source_ids, tuple) or not source_ids or any(
            not isinstance(value, str) or not value.strip() for value in source_ids
        ) or len(set(source_ids)) != len(source_ids):
            raise ValueError("source_ids must be a non-empty tuple of unique source IDs")
        if not isinstance(policy_version, str) or not policy_version.strip():
            raise ValueError("policy_version must be non-empty")
        _fingerprint(consensus_fingerprint, "consensus_fingerprint")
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

        market, candidate, fixture = market_id.strip(), candidate_id.strip(), match.match_id.strip()
        payload = {
            "market_id": market, "candidate_id": candidate, "match_id": fixture,
            "outcome": int(match.over_2_5), "source_provenance": match.source.strip(),
            "settled_at_utc": retrieved.isoformat().replace("+00:00", "Z"),
            "retrieved_at_utc": retrieved.isoformat().replace("+00:00", "Z"),
        }
        encoded = _json(payload)
        settlement_fp = _sha(payload)
        event_id = "shadow-settlement:" + settlement_fp
        event = AuditEvent(
            event_id=event_id,
            event_type=AuditEventType.SHADOW_SETTLEMENT_VERIFIED,
            occurred_at_utc=retrieved,
            fixture_ids=(fixture,),
            reconciliation_ref=consensus_fingerprint,
            evidence_refs=tuple(sorted(set(source_ids))) + (
                "policy:" + policy_version.strip(), "settlement:" + settlement_fp,
            ),
            detail_code="verified_shadow_settlement",
        )

        with self._lock:
            connection = self._connection
            connection.execute("BEGIN IMMEDIATE")
            try:
                forecast = connection.execute(
                    "SELECT competition, home_team, away_team, kickoff_utc FROM shadow_forecasts "
                    "WHERE market_id=? AND candidate_id=? AND match_id=?",
                    (market, candidate, fixture),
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
                if retrieved < expected_kickoff.astimezone(timezone.utc):
                    raise ValueError("fixture cannot be settled before kickoff")

                rows = connection.execute(
                    "SELECT sequence, event_json, previous_hash, entry_hash "
                    "FROM shadow_settlement_audit_entries ORDER BY sequence"
                ).fetchall()
                entries = []
                for row in rows:
                    data = json.loads(row["event_json"])
                    timestamp = data["occurred_at_utc"]
                    if timestamp.endswith("Z"):
                        timestamp = timestamp[:-1] + "+00:00"
                    data["occurred_at_utc"] = datetime.fromisoformat(timestamp)
                    for field in ("retrieval_ids", "incident_ids", "fixture_ids", "evidence_refs"):
                        data[field] = tuple(data[field])
                    data["event_type"] = AuditEventType(data["event_type"])
                    data["disposition"] = ReviewDisposition(data["disposition"])
                    entries.append(AuditEntry(
                        row["sequence"], AuditEvent(**data), row["previous_hash"], row["entry_hash"]
                    ))
                audit = IntegrityAuditLedger(entries=tuple(entries))

                existing = connection.execute(
                    "SELECT payload_json, settlement_fingerprint FROM shadow_settlements "
                    "WHERE market_id=? AND candidate_id=? AND match_id=?",
                    (market, candidate, fixture),
                ).fetchone()
                if existing is not None:
                    if existing["payload_json"] != encoded:
                        raise ValueError("fixture already has a conflicting shadow settlement")
                    matching = [entry for entry in audit.entries if entry.event.event_id == event_id]
                    if len(matching) != 1 or matching[0].event.payload() != event.payload():
                        raise ValueError("existing settlement is missing its matching verified audit event")
                    connection.execute("COMMIT")
                    return {"settlement_fingerprint": existing["settlement_fingerprint"], "audit_event_id": event_id, "status": "existing_verified_settlement_reused"}

                updated = audit.append(event)
                entry = updated.entries[-1]
                connection.execute(
                    "INSERT INTO shadow_settlements VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (market, candidate, fixture, payload["outcome"], payload["source_provenance"],
                     payload["settled_at_utc"], payload["retrieved_at_utc"], encoded, settlement_fp),
                )
                event_json = _json(event.payload())
                connection.execute(
                    "INSERT INTO shadow_settlement_audit_entries "
                    "(sequence, event_id, event_json, previous_hash, entry_hash) VALUES (?, ?, ?, ?, ?)",
                    (entry.sequence, event.event_id, event_json, entry.previous_hash, entry.entry_hash),
                )
                connection.execute("COMMIT")
                return {"settlement_fingerprint": settlement_fp, "audit_event_id": event_id, "audit_entry_hash": entry.entry_hash, "status": "verified_settlement_recorded"}
            except Exception:
                if connection.in_transaction:
                    connection.execute("ROLLBACK")
                raise

    def load_verified_settlement_audit(self) -> IntegrityAuditLedger:
        """Load and verify the settlement audit chain; corruption fails closed."""
        with self._lock:
            rows = self._connection.execute(
                "SELECT sequence, event_json, previous_hash, entry_hash "
                "FROM shadow_settlement_audit_entries ORDER BY sequence"
            ).fetchall()
        entries = []
        for row in rows:
            data = json.loads(row["event_json"])
            timestamp = data["occurred_at_utc"]
            if timestamp.endswith("Z"):
                timestamp = timestamp[:-1] + "+00:00"
            data["occurred_at_utc"] = datetime.fromisoformat(timestamp)
            for field in ("retrieval_ids", "incident_ids", "fixture_ids", "evidence_refs"):
                data[field] = tuple(data[field])
            data["event_type"] = AuditEventType(data["event_type"])
            data["disposition"] = ReviewDisposition(data["disposition"])
            entries.append(AuditEntry(
                row["sequence"], AuditEvent(**data), row["previous_hash"], row["entry_hash"]
            ))
        return IntegrityAuditLedger(entries=tuple(entries))

    def verify_verified_settlement_integrity(self) -> dict:
        """Cross-check every settlement row against exactly one valid audit event.

        This is read-only. It verifies the audit hash chain, row fingerprints,
        deterministic event IDs and bidirectional settlement/audit coverage.
        """
        audit = self.load_verified_settlement_audit()
        with self._lock:
            settlement_rows = self._connection.execute(
                "SELECT market_id, candidate_id, match_id, payload_json, settlement_fingerprint "
                "FROM shadow_settlements ORDER BY market_id, candidate_id, match_id"
            ).fetchall()
            audit_rows = self._connection.execute(
                "SELECT sequence, event_id FROM shadow_settlement_audit_entries ORDER BY sequence"
            ).fetchall()

        issues: list[str] = []
        if len(audit_rows) != len(audit.entries):
            issues.append("audit_row_entry_count_mismatch")
        for row, entry in zip(audit_rows, audit.entries):
            if row["sequence"] != entry.sequence:
                issues.append("audit_sequence_column_mismatch")
            if row["event_id"] != entry.event.event_id:
                issues.append("audit_event_id_column_mismatch")

        events_by_id = {entry.event.event_id: entry.event for entry in audit.entries}
        matched_event_ids: set[str] = set()
        for row in settlement_rows:
            try:
                payload = json.loads(row["payload_json"])
                if _json(payload) != row["payload_json"]:
                    issues.append("settlement_payload_not_canonical")
                expected_fp = _sha(payload)
                if expected_fp != row["settlement_fingerprint"]:
                    issues.append("settlement_fingerprint_mismatch")
                if (
                    payload.get("market_id") != row["market_id"]
                    or payload.get("candidate_id") != row["candidate_id"]
                    or payload.get("match_id") != row["match_id"]
                ):
                    issues.append("settlement_primary_key_payload_mismatch")
                event_id = "shadow-settlement:" + row["settlement_fingerprint"]
                event = events_by_id.get(event_id)
                if event is None:
                    issues.append("settlement_missing_audit_event")
                    continue
                if event_id in matched_event_ids:
                    issues.append("duplicate_settlement_audit_mapping")
                    continue
                matched_event_ids.add(event_id)
                refs = set(event.evidence_refs)
                if (
                    event.event_type != AuditEventType.SHADOW_SETTLEMENT_VERIFIED
                    or event.fixture_ids != (row["match_id"],)
                    or "settlement:" + row["settlement_fingerprint"] not in refs
                    or event.detail_code != "verified_shadow_settlement"
                ):
                    issues.append("settlement_audit_event_mismatch")
            except (TypeError, ValueError, KeyError, json.JSONDecodeError):
                issues.append("settlement_payload_invalid")

        for event_id, event in events_by_id.items():
            if event_id not in matched_event_ids:
                issues.append("orphan_verified_settlement_audit_event")
                break

        return {
            "valid": not issues,
            "settlement_count": len(settlement_rows),
            "audit_event_count": len(audit.entries),
            "matched_count": len(matched_event_ids),
            "issues": sorted(set(issues)),
            "audit_head_hash": audit.head_hash,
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
