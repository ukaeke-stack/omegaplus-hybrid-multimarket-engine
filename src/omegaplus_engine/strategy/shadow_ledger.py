"""Append-only paired champion shadow forecasts and settled outcomes.

This ledger records identical-fixture comparisons. It does not fetch results,
authenticate providers, compute confidence intervals, or authorize promotion.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import sqlite3
import threading


def _utc(value: datetime, name: str) -> str:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _text(value: str, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be non-empty")
    return value.strip()


def _distribution(value: dict, name: str) -> str:
    if not isinstance(value, dict) or not value:
        raise ValueError(f"{name} must be a non-empty probability mapping")
    normalized = {}
    for key, probability in value.items():
        label = _text(key, f"{name} outcome")
        if isinstance(probability, bool) or not isinstance(probability, (int, float)):
            raise ValueError(f"{name} probabilities must be numeric")
        number = float(probability)
        if not math.isfinite(number) or not 0 <= number <= 1:
            raise ValueError(f"{name} probabilities must be finite and within [0, 1]")
        normalized[label] = number
    if abs(sum(normalized.values()) - 1.0) > 1e-8:
        raise ValueError(f"{name} probabilities must sum to 1")
    return json.dumps(normalized, sort_keys=True, separators=(",", ":"), allow_nan=False)


@dataclass(frozen=True, slots=True)
class PairedShadowForecast:
    fixture_id: str
    market_id: str
    candidate_id: str
    benchmark_candidate_id: str
    forecast_at_utc: datetime
    fit_cutoff_utc: datetime
    kickoff_utc: datetime
    candidate_probabilities: dict[str, float]
    benchmark_probabilities: dict[str, float]
    code_version: str
    artifact_fingerprint: str
    competition: str
    home_team: str
    away_team: str
    source_provenance: str

    def __post_init__(self) -> None:
        for name in ("fixture_id", "market_id", "candidate_id", "benchmark_candidate_id",
                     "code_version", "artifact_fingerprint", "competition", "home_team",
                     "away_team", "source_provenance"):
            _text(getattr(self, name), name)
        if self.candidate_id == self.benchmark_candidate_id:
            raise ValueError("candidate and benchmark identities must differ")
        fit = datetime.fromisoformat(_utc(self.fit_cutoff_utc, "fit_cutoff_utc").replace("Z", "+00:00"))
        forecast = datetime.fromisoformat(_utc(self.forecast_at_utc, "forecast_at_utc").replace("Z", "+00:00"))
        kickoff = datetime.fromisoformat(_utc(self.kickoff_utc, "kickoff_utc").replace("Z", "+00:00"))
        if not fit < forecast < kickoff:
            raise ValueError("fit cutoff, forecast time, and kickoff must be strictly chronological")
        if self.home_team.strip().casefold() == self.away_team.strip().casefold():
            raise ValueError("home and away teams must differ")
        candidate = _distribution(self.candidate_probabilities, "candidate_probabilities")
        benchmark = _distribution(self.benchmark_probabilities, "benchmark_probabilities")
        if set(json.loads(candidate)) != set(json.loads(benchmark)):
            raise ValueError("candidate and benchmark must use the identical outcome universe")
        if not self.artifact_fingerprint.startswith("sha256:") or len(self.artifact_fingerprint) != 71:
            raise ValueError("artifact_fingerprint must be a SHA-256 fingerprint")
        try:
            int(self.artifact_fingerprint[7:], 16)
        except ValueError as exc:
            raise ValueError("artifact_fingerprint must be a SHA-256 fingerprint") from exc


class ShadowForecastSettlementLedger:
    """SQLite append-only ledger; identical retries are idempotent."""

    def __init__(self, database: str | Path = ":memory:") -> None:
        self._db = sqlite3.connect(str(database), check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        self._db.executescript("""
            CREATE TABLE IF NOT EXISTS shadow_forecasts (
                fixture_id TEXT NOT NULL,
                market_id TEXT NOT NULL,
                candidate_id TEXT NOT NULL,
                benchmark_candidate_id TEXT NOT NULL,
                forecast_at_utc TEXT NOT NULL,
                fit_cutoff_utc TEXT NOT NULL,
                kickoff_utc TEXT NOT NULL,
                candidate_probabilities_json TEXT NOT NULL,
                benchmark_probabilities_json TEXT NOT NULL,
                code_version TEXT NOT NULL,
                artifact_fingerprint TEXT NOT NULL,
                competition TEXT NOT NULL,
                home_team TEXT NOT NULL,
                away_team TEXT NOT NULL,
                source_provenance TEXT NOT NULL,
                record_fingerprint TEXT NOT NULL,
                PRIMARY KEY(fixture_id, market_id, candidate_id, benchmark_candidate_id)
            );
            CREATE TABLE IF NOT EXISTS shadow_settlements (
                fixture_id TEXT NOT NULL,
                market_id TEXT NOT NULL,
                outcome_id TEXT NOT NULL,
                source_provenance TEXT NOT NULL,
                settled_at_utc TEXT NOT NULL,
                retrieved_at_utc TEXT NOT NULL,
                record_fingerprint TEXT NOT NULL,
                PRIMARY KEY(fixture_id, market_id),
            );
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
            self._db.close()

    @staticmethod
    def _digest(payload: dict) -> str:
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
        return "sha256:" + hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def record_pair(self, forecast: PairedShadowForecast) -> dict:
        if not isinstance(forecast, PairedShadowForecast):
            raise ValueError("forecast must be a PairedShadowForecast")
        payload = {
            "fixture_id": forecast.fixture_id, "market_id": forecast.market_id,
            "candidate_id": forecast.candidate_id,
            "benchmark_candidate_id": forecast.benchmark_candidate_id,
            "forecast_at_utc": _utc(forecast.forecast_at_utc, "forecast_at_utc"),
            "fit_cutoff_utc": _utc(forecast.fit_cutoff_utc, "fit_cutoff_utc"),
            "kickoff_utc": _utc(forecast.kickoff_utc, "kickoff_utc"),
            "candidate_probabilities": json.loads(_distribution(forecast.candidate_probabilities, "candidate_probabilities")),
            "benchmark_probabilities": json.loads(_distribution(forecast.benchmark_probabilities, "benchmark_probabilities")),
            "code_version": forecast.code_version, "artifact_fingerprint": forecast.artifact_fingerprint,
            "competition": forecast.competition, "home_team": forecast.home_team,
            "away_team": forecast.away_team, "source_provenance": forecast.source_provenance,
        }
        fingerprint = self._digest(payload)
        values = (
            payload["fixture_id"], payload["market_id"], payload["candidate_id"],
            payload["benchmark_candidate_id"], payload["forecast_at_utc"], payload["fit_cutoff_utc"],
            payload["kickoff_utc"], json.dumps(payload["candidate_probabilities"], sort_keys=True),
            json.dumps(payload["benchmark_probabilities"], sort_keys=True), payload["code_version"],
            payload["artifact_fingerprint"], payload["competition"], payload["home_team"],
            payload["away_team"], payload["source_provenance"], fingerprint,
        )
        with self._lock:
            fixture_rows = self._db.execute(
                "SELECT forecast_at_utc, fit_cutoff_utc, kickoff_utc, competition, home_team, away_team "
                "FROM shadow_forecasts WHERE fixture_id=? AND market_id=?",
                values[:2],
            ).fetchall()
            for row in fixture_rows:
                if tuple(row) != (payload["forecast_at_utc"], payload["fit_cutoff_utc"],
                                  payload["kickoff_utc"], payload["competition"],
                                  payload["home_team"], payload["away_team"]):
                    raise ValueError("all paired forecasts for a fixture/market must share the same snapshot and fixture identity")
            existing = self._db.execute(
                "SELECT record_fingerprint FROM shadow_forecasts WHERE fixture_id=? AND market_id=? AND candidate_id=? AND benchmark_candidate_id=?",
                values[:4],
            ).fetchone()
            if existing:
                if existing["record_fingerprint"] != fingerprint:
                    raise ValueError("conflicting forecast already exists for this fixture/market/model pair")
                return {"status": "already_recorded", "record_fingerprint": fingerprint}
            self._db.execute(
                "INSERT INTO shadow_forecasts VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", values
            )
        return {"status": "recorded", "record_fingerprint": fingerprint}

    def settle(
        self, fixture_id: str, market_id: str, outcome_id: str, *,
        source_provenance: str, settled_at_utc: datetime, retrieved_at_utc: datetime,
    ) -> dict:
        fixture = _text(fixture_id, "fixture_id")
        market = _text(market_id, "market_id")
        outcome = _text(outcome_id, "outcome_id")
        source = _text(source_provenance, "source_provenance")
        settled = _utc(settled_at_utc, "settled_at_utc")
        retrieved = _utc(retrieved_at_utc, "retrieved_at_utc")
        settled_dt = datetime.fromisoformat(settled.replace("Z", "+00:00"))
        retrieved_dt = datetime.fromisoformat(retrieved.replace("Z", "+00:00"))
        if retrieved_dt < settled_dt:
            raise ValueError("result retrieval cannot precede settlement time")
        with self._lock:
            rows = self._db.execute(
                "SELECT kickoff_utc, candidate_probabilities_json, benchmark_probabilities_json "
                "FROM shadow_forecasts WHERE fixture_id=? AND market_id=?",
                (fixture, market),
            ).fetchall()
            if not rows:
                raise LookupError("no paired shadow forecast exists for fixture and market")
            if len(rows) < 1:
                raise ValueError("at least one paired forecast is required")
            kickoff = datetime.fromisoformat(rows[0]["kickoff_utc"].replace("Z", "+00:00"))
            if settled_dt < kickoff:
                raise ValueError("settlement cannot precede fixture kickoff")
            for row in rows:
                outcomes = set(json.loads(row["candidate_probabilities_json"]))
                if outcome not in outcomes or outcomes != set(json.loads(row["benchmark_probabilities_json"])):
                    raise ValueError("settled outcome is outside the forecast outcome universe")
                if row["kickoff_utc"] != rows[0]["kickoff_utc"]:
                    raise ValueError("paired forecasts do not share the same kickoff")
            payload = {
                "fixture_id": fixture, "market_id": market, "outcome_id": outcome,
                "source_provenance": source, "settled_at_utc": settled,
                "retrieved_at_utc": retrieved,
            }
            fingerprint = self._digest(payload)
            existing = self._db.execute(
                "SELECT record_fingerprint FROM shadow_settlements WHERE fixture_id=? AND market_id=?",
                (fixture, market),
            ).fetchone()
            if existing:
                if existing["record_fingerprint"] != fingerprint:
                    raise ValueError("conflicting settlement already exists; corrections require a separate revision protocol")
                return {"status": "already_settled", "record_fingerprint": fingerprint}
            self._db.execute(
                "INSERT INTO shadow_settlements VALUES (?,?,?,?,?,?,?)",
                (fixture, market, outcome, source, settled, retrieved, fingerprint),
            )
        return {"status": "settled", "record_fingerprint": fingerprint}

    def list_settled_pairs(self, market_id: str, *, candidate_id: str, benchmark_candidate_id: str) -> list[dict]:
        market = _text(market_id, "market_id")
        candidate = _text(candidate_id, "candidate_id")
        benchmark = _text(benchmark_candidate_id, "benchmark_candidate_id")
        with self._lock:
            rows = self._db.execute(
                """SELECT f.*, s.outcome_id, s.source_provenance AS settlement_source,
                          s.settled_at_utc, s.retrieved_at_utc, s.record_fingerprint AS settlement_fingerprint
                   FROM shadow_forecasts f JOIN shadow_settlements s
                     ON s.fixture_id=f.fixture_id AND s.market_id=f.market_id
                   WHERE f.market_id=? AND f.candidate_id=? AND f.benchmark_candidate_id=?
                   ORDER BY f.kickoff_utc, f.fixture_id""",
                (market, candidate, benchmark),
            ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["candidate_probabilities"] = json.loads(item.pop("candidate_probabilities_json"))
            item["benchmark_probabilities"] = json.loads(item.pop("benchmark_probabilities_json"))
            result.append(item)
        return result
