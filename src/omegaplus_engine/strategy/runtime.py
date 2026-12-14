"""Shadow-only execution adapter for the registered market champion."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Iterable

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.strategy.champion import ChampionRegistry
from omegaplus_engine.strategy.contracts import StrategyCandidate
from omegaplus_engine.strategy.runner import run_strategy_candidate


def run_champion_shadow_forecast(
    registry: ChampionRegistry,
    market_id: str,
    history: Iterable[MatchRecord],
    *,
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
