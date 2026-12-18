"""Shadow-only execution adapter for the registered market champion."""
from __future__ import annotations

from datetime import datetime, timezone
from functools import wraps
from typing import Iterable

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.strategy.champion import ChampionRegistry
from omegaplus_engine.strategy.market_eligibility import MarketEligibilityRegistry
from omegaplus_engine.strategy.contracts import StrategyCandidate
from omegaplus_engine.strategy.runner import run_strategy_candidate
from omegaplus_engine.strategy.shadow import ShadowForecastLedger


def _forecast_eligibility_guard(market_argument: str):
    """Serialize the full shadow-forecast operation against market suspension."""
    def decorate(function):
        @wraps(function)
        def guarded(*args, **kwargs):
            eligibility_registry = kwargs.get("eligibility_registry")
            if not isinstance(eligibility_registry, MarketEligibilityRegistry):
                return function(*args, **kwargs)
            market = kwargs.get(market_argument)
            if market is None and len(args) > 1:
                market = args[1]
            if isinstance(market, StrategyCandidate):
                market = market.market_id
            # Check before execution, but do not hold SQLite's writer lock
            # while model fitting runs. Recheck before returning so a market
            # suspended mid-computation cannot publish a stale forecast.
            with eligibility_registry.forecast_guard(market):
                pass
            result = function(*args, **kwargs)
            with eligibility_registry.forecast_guard(market):
                return result
        return guarded
    return decorate


@_forecast_eligibility_guard("market_id")
def run_champion_shadow_forecast(
    registry: ChampionRegistry,
    market_id: str,
    history: Iterable[MatchRecord],
    *,
    eligibility_registry: MarketEligibilityRegistry,
    fit_cutoff_utc: datetime,
    forecast_at_utc: datetime,
    expected_code_version: str,
    home_team: str,
    away_team: str,
    competition: str,
) -> dict:
    """Execute the current registered champion as a non-production shadow forecast.

    The adapter refuses missing champions, mismatched code versions, corrupted
    candidate manifests, and fit cutoffs at or after the forecast timestamp.
    The underlying strategy runner remains research-only; this function never
    marks a forecast production-approved or deploys a model.
    """
    if not isinstance(registry, ChampionRegistry):
        raise ValueError("registry must be a ChampionRegistry")
    if not isinstance(eligibility_registry, MarketEligibilityRegistry):
        raise ValueError("eligibility_registry must be a MarketEligibilityRegistry")
    if not isinstance(market_id, str) or not market_id.strip():
        raise ValueError("market_id must be non-empty")
    if not isinstance(expected_code_version, str) or not expected_code_version.strip():
        raise ValueError("expected_code_version must be non-empty")
    for name, value in (("fit_cutoff_utc", fit_cutoff_utc), ("forecast_at_utc", forecast_at_utc)):
        if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
            raise ValueError(f"{name} must be timezone-aware")
    cutoff = fit_cutoff_utc.astimezone(timezone.utc)
    forecast_at = forecast_at_utc.astimezone(timezone.utc)
    if cutoff >= forecast_at:
        raise ValueError("fit_cutoff_utc must be earlier than forecast_at_utc")

    eligibility = eligibility_registry.get_state(market_id)
    if eligibility.get("eligible") is not True:
        raise PermissionError(f"market is not approved for forecasting: {eligibility.get('state')}")
    champion = registry.get_champion(market_id)
    if champion is None:
        raise LookupError(f"no registered champion exists for market: {market_id}")
    promoted_at = datetime.fromisoformat(champion["promoted_at_utc"].replace("Z", "+00:00"))
    if forecast_at < promoted_at.astimezone(timezone.utc):
        raise ValueError("forecast_at_utc cannot precede champion activation")
    manifest = champion.get("candidate")
    if not isinstance(manifest, dict):
        raise ValueError("registered champion candidate manifest is missing")
    candidate = StrategyCandidate(
        market_id=manifest["market_id"],
        strategy_family=manifest["strategy_family"],
        parameters=manifest["parameters"],
        code_version=manifest["code_version"],
        hypothesis=manifest["hypothesis"],
        parent_strategy_id=manifest.get("parent_strategy_id"),
    )
    if candidate.candidate_id != champion.get("candidate_id") or candidate.candidate_id != manifest.get("candidate_id"):
        raise ValueError("registered champion candidate identity does not match its immutable manifest")
    if candidate.market_id != market_id:
        raise ValueError("registered champion market does not match requested market")
    if candidate.code_version != expected_code_version:
        raise RuntimeError("registered champion code version does not match the executing runtime")
    if candidate.artifact_fingerprint != champion.get("artifact_fingerprint"):
        raise ValueError("registered champion artifact fingerprint does not match its candidate manifest")

    result = run_strategy_candidate(
        candidate,
        tuple(history),
        fit_cutoff_utc=cutoff,
        home_team=home_team,
        away_team=away_team,
        competition=competition,
    )
    return {
        "market_id": market_id,
        "champion_version_id": champion["version_id"],
        "candidate_id": candidate.candidate_id,
        "artifact_fingerprint": candidate.artifact_fingerprint,
        "forecast_at_utc": forecast_at.isoformat().replace("+00:00", "Z"),
        "fit_cutoff_utc": cutoff.isoformat().replace("+00:00", "Z"),
        "forecast": result,
        "status": "shadow_forecast_not_production",
        "production_eligible": False,
        "deployment_authorized": False,
    }



@_forecast_eligibility_guard("candidate")
def run_candidate_shadow_forecast(
    champion_registry: ChampionRegistry,
    candidate: StrategyCandidate,
    benchmark: StrategyCandidate,
    history: Iterable[MatchRecord],
    *,
    eligibility_registry: MarketEligibilityRegistry,
    ledger: ShadowForecastLedger,
    match_id: str,
    competition: str,
    kickoff_utc: datetime,
    fit_cutoff_utc: datetime,
    forecast_at_utc: datetime,
    candidate_frozen_at_utc: datetime,
    research_dataset_fingerprint: str,
    expected_candidate_code_version: str,
    expected_benchmark_code_version: str,
    home_team: str,
    away_team: str,
) -> dict:
    """Forecast a frozen research candidate alongside the active champion.

    Both strategies use the same leakage-safe history and fixture. The paired
    forecast is appended before kickoff and is never production-approved.
    """
    if not isinstance(champion_registry, ChampionRegistry):
        raise ValueError("champion_registry must be a ChampionRegistry")
    if not isinstance(eligibility_registry, MarketEligibilityRegistry):
        raise ValueError("eligibility_registry must be a MarketEligibilityRegistry")
    if not isinstance(ledger, ShadowForecastLedger):
        raise ValueError("ledger must be a ShadowForecastLedger")
    if not isinstance(candidate, StrategyCandidate) or not isinstance(benchmark, StrategyCandidate):
        raise ValueError("candidate and benchmark must be StrategyCandidate values")
    if candidate.market_id != benchmark.market_id:
        raise ValueError("candidate and benchmark must use the same market")
    eligibility = eligibility_registry.get_state(candidate.market_id)
    if eligibility.get("eligible") is not True:
        raise PermissionError(f"market is not approved for forecasting: {eligibility.get('state')}")
    if candidate.market_id != "over_2_5":
        raise NotImplementedError("paired shadow runtime currently supports only the over_2_5 market")
    if candidate.candidate_id == benchmark.candidate_id:
        raise ValueError("candidate must be distinct from the active champion benchmark")
    if candidate.code_version != expected_candidate_code_version:
        raise RuntimeError("candidate code version does not match the executing runtime")
    if benchmark.code_version != expected_benchmark_code_version:
        raise RuntimeError("benchmark code version does not match the executing runtime")
    for name, value in (
        ("kickoff_utc", kickoff_utc), ("fit_cutoff_utc", fit_cutoff_utc),
        ("forecast_at_utc", forecast_at_utc), ("candidate_frozen_at_utc", candidate_frozen_at_utc),
    ):
        if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
            raise ValueError(f"{name} must be timezone-aware")
    kickoff = kickoff_utc.astimezone(timezone.utc)
    cutoff = fit_cutoff_utc.astimezone(timezone.utc)
    forecast_at = forecast_at_utc.astimezone(timezone.utc)
    frozen = candidate_frozen_at_utc.astimezone(timezone.utc)
    if cutoff >= forecast_at:
        raise ValueError("fit_cutoff_utc must be earlier than forecast_at_utc")
    if frozen > forecast_at:
        raise ValueError("candidate_frozen_at_utc must be at or before forecast_at_utc")
    if forecast_at >= kickoff:
        raise ValueError("shadow forecast must be recorded before fixture kickoff")

    active = champion_registry.get_champion(candidate.market_id)
    if active is None:
        raise LookupError("no active champion is registered for the candidate market")
    if active.get("candidate_id") != benchmark.candidate_id:
        raise ValueError("benchmark candidate does not match the active market champion")
    if active.get("artifact_fingerprint") != benchmark.artifact_fingerprint:
        raise ValueError("benchmark artifact does not match the active market champion")
    activated = datetime.fromisoformat(active["promoted_at_utc"].replace("Z", "+00:00"))
    if forecast_at < activated.astimezone(timezone.utc):
        raise ValueError("forecast_at_utc cannot precede active champion activation")
    if not isinstance(match_id, str) or not match_id.strip():
        raise ValueError("match_id must be non-empty")
    if not isinstance(competition, str) or not competition.strip():
        raise ValueError("competition must be non-empty")

    rows = tuple(history)
    candidate_result = run_strategy_candidate(
        candidate, rows, fit_cutoff_utc=cutoff,
        home_team=home_team, away_team=away_team, competition=competition,
    )
    benchmark_result = run_strategy_candidate(
        benchmark, rows, fit_cutoff_utc=cutoff,
        home_team=home_team, away_team=away_team, competition=competition,
    )
    with eligibility_registry.forecast_guard(candidate.market_id):
        recorded = ledger.record_paired_forecast(
                candidate, benchmark,
            match_id=match_id,
            competition=competition,
            home_team=home_team,
            away_team=away_team,
            kickoff_utc=kickoff,
            forecast_at_utc=forecast_at,
            candidate_frozen_at_utc=frozen,
            research_dataset_fingerprint=research_dataset_fingerprint,
            candidate_probability=candidate_result["prediction"]["over_2_5_probability"],
            benchmark_probability=benchmark_result["prediction"]["over_2_5_probability"],
        )
    return {
        "market_id": candidate.market_id,
        "match_id": match_id,
        "candidate_id": candidate.candidate_id,
        "benchmark_id": benchmark.candidate_id,
        "candidate_artifact_fingerprint": candidate.artifact_fingerprint,
        "benchmark_artifact_fingerprint": benchmark.artifact_fingerprint,
        "forecast_at_utc": forecast_at.isoformat().replace("+00:00", "Z"),
        "kickoff_utc": kickoff.isoformat().replace("+00:00", "Z"),
        "candidate_forecast": candidate_result,
        "benchmark_forecast": benchmark_result,
        "ledger_record": recorded,
        "status": "paired_shadow_forecast_not_production",
        "promotion_eligible": False,
        "deployment_authorized": False,
    }


@_forecast_eligibility_guard("market_id")
def run_active_champion_health_shadow_forecast(
    registry: ChampionRegistry,
    market_id: str,
    history: Iterable[MatchRecord],
    *,
    eligibility_registry: MarketEligibilityRegistry,
    ledger: ShadowForecastLedger,
    match_id: str,
    competition: str,
    kickoff_utc: datetime,
    fit_cutoff_utc: datetime,
    forecast_at_utc: datetime,
    research_dataset_fingerprint: str,
    expected_current_code_version: str,
    expected_previous_code_version: str,
    home_team: str,
    away_team: str,
) -> dict:
    """Record the active champion and its immediately prior champion on one fixture.

    This is a post-promotion health shadow, distinct from a challenger-vs-champion
    research forecast. Both versions execute on the same history and cutoff.
    """
    if not isinstance(registry, ChampionRegistry):
        raise ValueError("registry must be a ChampionRegistry")
    if not isinstance(eligibility_registry, MarketEligibilityRegistry):
        raise ValueError("eligibility_registry must be a MarketEligibilityRegistry")
    if not isinstance(ledger, ShadowForecastLedger):
        raise ValueError("ledger must be a ShadowForecastLedger")
    if not isinstance(market_id, str) or not market_id.strip():
        raise ValueError("market_id must be non-empty")
    if market_id.strip() != "over_2_5":
        raise NotImplementedError("active champion health shadow currently supports only over_2_5")
    eligibility = eligibility_registry.get_state(market_id.strip())
    if eligibility.get("eligible") is not True:
        raise PermissionError(f"market is not approved for forecasting: {eligibility.get('state')}")
    for name, value in (
        ("kickoff_utc", kickoff_utc), ("fit_cutoff_utc", fit_cutoff_utc),
        ("forecast_at_utc", forecast_at_utc),
    ):
        if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
            raise ValueError(f"{name} must be timezone-aware")
    kickoff = kickoff_utc.astimezone(timezone.utc)
    cutoff = fit_cutoff_utc.astimezone(timezone.utc)
    forecast_at = forecast_at_utc.astimezone(timezone.utc)
    if not cutoff < forecast_at < kickoff:
        raise ValueError("fit cutoff, forecast time and kickoff must be strictly chronological")

    current_snapshot = registry.get_champion(market_id.strip())
    previous_snapshot = registry.get_previous_champion(market_id.strip())
    if current_snapshot is None:
        raise LookupError("no active champion is registered for market")
    if previous_snapshot is None:
        raise LookupError("no previous champion version exists for paired health monitoring")

    def restore(snapshot: dict, label: str) -> StrategyCandidate:
        manifest = snapshot.get("candidate")
        if not isinstance(manifest, dict):
            raise ValueError(f"{label} champion manifest is missing")
        restored = StrategyCandidate(
            market_id=manifest["market_id"],
            strategy_family=manifest["strategy_family"],
            parameters=manifest["parameters"],
            code_version=manifest["code_version"],
            hypothesis=manifest["hypothesis"],
            parent_strategy_id=manifest.get("parent_strategy_id"),
        )
        if restored.candidate_id != snapshot.get("candidate_id") or restored.candidate_id != manifest.get("candidate_id"):
            raise ValueError(f"{label} champion candidate identity does not match its immutable manifest")
        if restored.market_id != market_id.strip():
            raise ValueError(f"{label} champion market does not match requested market")
        if restored.artifact_fingerprint != snapshot.get("artifact_fingerprint"):
            raise ValueError(f"{label} champion artifact fingerprint does not match its manifest")
        return restored

    current = restore(current_snapshot, "active")
    previous = restore(previous_snapshot, "previous")
    if current.candidate_id == previous.candidate_id:
        raise ValueError("active and previous champion identities must differ")
    if current.code_version != expected_current_code_version:
        raise RuntimeError("active champion code version does not match executing runtime")
    if previous.code_version != expected_previous_code_version:
        raise RuntimeError("previous champion code version does not match executing runtime")
    activated = datetime.fromisoformat(current_snapshot["promoted_at_utc"].replace("Z", "+00:00")).astimezone(timezone.utc)
    if forecast_at < activated:
        raise ValueError("health shadow forecast cannot precede active champion activation")
    for name, value in (("match_id", match_id), ("competition", competition),
                        ("home_team", home_team), ("away_team", away_team)):
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{name} must be non-empty")

    rows = tuple(history)
    active_result = run_strategy_candidate(
        current, rows, fit_cutoff_utc=cutoff,
        home_team=home_team, away_team=away_team, competition=competition,
    )
    previous_result = run_strategy_candidate(
        previous, rows, fit_cutoff_utc=cutoff,
        home_team=home_team, away_team=away_team, competition=competition,
    )
    with eligibility_registry.forecast_guard(market_id.strip()):
        recorded = ledger.record_paired_forecast(
                current, previous,
            match_id=match_id,
            competition=competition,
            home_team=home_team,
            away_team=away_team,
            kickoff_utc=kickoff,
            forecast_at_utc=forecast_at,
            candidate_frozen_at_utc=activated,
            research_dataset_fingerprint=research_dataset_fingerprint,
            candidate_probability=active_result["prediction"]["over_2_5_probability"],
            benchmark_probability=previous_result["prediction"]["over_2_5_probability"],
        )
    return {
        "market_id": market_id.strip(),
        "match_id": match_id,
        "candidate_id": current.candidate_id,
        "benchmark_id": previous.candidate_id,
        "candidate_artifact_fingerprint": current.artifact_fingerprint,
        "benchmark_artifact_fingerprint": previous.artifact_fingerprint,
        "forecast_at_utc": forecast_at.isoformat().replace("+00:00", "Z"),
        "kickoff_utc": kickoff.isoformat().replace("+00:00", "Z"),
        "candidate_forecast": active_result,
        "benchmark_forecast": previous_result,
        "ledger_record": recorded,
        "status": "active_champion_health_shadow_not_production",
        "production_eligible": False,
        "deployment_authorized": False,
    }
