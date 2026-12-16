"""Orchestrate settled shadow evidence into champion health decisions."""
from __future__ import annotations

from datetime import datetime, timezone

from omegaplus_engine.strategy.champion import ChampionRegistry
from omegaplus_engine.strategy.health import (
    ChampionHealthMonitor,
    ChampionHealthPolicy,
)
from omegaplus_engine.strategy.shadow import ShadowForecastLedger


def evaluate_active_champion_health_window(
    registry: ChampionRegistry,
    ledger: ShadowForecastLedger,
    monitor: ChampionHealthMonitor,
    market_id: str,
    *,
    window_end_utc: datetime,
    recorded_at_utc: datetime,
    authorization_id: str,
    policy: ChampionHealthPolicy = ChampionHealthPolicy(),
    window_id: str | None = None,
    bootstrap_replicates: int = 2000,
    block_size: int = 5,
    confidence_level: float = 0.95,
) -> dict:
    """Build a post-activation evidence window and pass it to the rollback monitor.

    The window start is derived from the active champion's immutable promotion
    timestamp, not supplied by the caller. The monitor remains responsible for
    sample sufficiency, consecutive-window policy and bounded rollback auth.
    """
    if not isinstance(registry, ChampionRegistry):
        raise ValueError("registry must be a ChampionRegistry")
    if not isinstance(ledger, ShadowForecastLedger):
        raise ValueError("ledger must be a ShadowForecastLedger")
    if ledger.allows_unverified_settlement:
        raise PermissionError("champion health evidence cannot use a ledger configured for unverified settlement")
    if not isinstance(monitor, ChampionHealthMonitor):
        raise ValueError("monitor must be a ChampionHealthMonitor")
    if not isinstance(policy, ChampionHealthPolicy):
        raise ValueError("policy must be a ChampionHealthPolicy")
    if not isinstance(market_id, str) or not market_id.strip():
        raise ValueError("market_id must be non-empty")
    if not isinstance(authorization_id, str) or not authorization_id.strip():
        raise ValueError("authorization_id must be non-empty")
    for name, value in (("window_end_utc", window_end_utc), ("recorded_at_utc", recorded_at_utc)):
        if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
            raise ValueError(f"{name} must be timezone-aware")
    end = window_end_utc.astimezone(timezone.utc)
    recorded = recorded_at_utc.astimezone(timezone.utc)

    active = registry.get_champion(market_id.strip())
    previous = registry.get_previous_champion(market_id.strip())
    if active is None:
        raise LookupError("no active champion exists for health monitoring")
    if previous is None:
        raise LookupError("no previous champion exists for paired health monitoring")
    activation = datetime.fromisoformat(
        active["promoted_at_utc"].replace("Z", "+00:00")
    ).astimezone(timezone.utc)
    prior_windows = monitor.list_windows(market_id.strip())
    if prior_windows and prior_windows[-1]["candidate_id"] == active["candidate_id"]:
        start = datetime.fromisoformat(
            prior_windows[-1]["window_end_utc"].replace("Z", "+00:00")
        ).astimezone(timezone.utc)
    else:
        start = activation
    if start < activation:
        raise ValueError("health window cannot begin before active champion activation")
    if end <= start:
        raise ValueError("health window end must follow the previous window boundary")

    if isinstance(block_size, bool) or not isinstance(block_size, int) or block_size < 1:
        raise ValueError("block_size must be a positive integer")
    settled_count = ledger.count_settled_forecasts(
        market_id.strip(), active["candidate_id"],
        window_start_utc=start, window_end_utc=end,
    )
    if settled_count < 1:
        raise ValueError("health window has no settled paired observations")
    effective_block_size = min(block_size, settled_count)
    evidence = ledger.build_health_window(
        market_id.strip(),
        active["candidate_id"],
        benchmark_id=previous["candidate_id"],
        window_start_utc=start,
        window_end_utc=end,
        window_id=window_id,
        minimum_samples=1,
        bootstrap_replicates=bootstrap_replicates,
        block_size=effective_block_size,
        confidence_level=confidence_level,
    )
    decision = monitor.evaluate_window(
        registry,
        evidence,
        authorization_id=authorization_id.strip(),
        recorded_at_utc=recorded,
        policy=policy,
    )
    return {
        "health_window": evidence.to_dict(),
        "decision": decision,
        "status": decision["decision_status"],
        "rollback_action": decision["action"],
        "production_deployment_performed": False,
    }
