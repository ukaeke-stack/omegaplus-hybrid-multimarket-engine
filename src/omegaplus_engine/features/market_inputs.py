"""Market-specific input requirements and fail-closed feature validation."""
from __future__ import annotations
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from omegaplus_engine.markets.catalog import get_market

@dataclass(frozen=True, slots=True)
class FeatureRequirement:
    feature_key: str
    domain: str
    scope_type: str
    scope_role: str

_REQUIREMENTS = {
    "over_2_5": (
        FeatureRequirement("home_goals_for_avg", "team_statistics", "team", "home"),
        FeatureRequirement("home_goals_against_avg", "team_statistics", "team", "home"),
        FeatureRequirement("away_goals_for_avg", "team_statistics", "team", "away"),
        FeatureRequirement("away_goals_against_avg", "team_statistics", "team", "away"),
        FeatureRequirement("competition_goals_per_match", "team_statistics", "competition", "competition"),
    )
}

def requirements_for_market(market_id: str) -> tuple[FeatureRequirement, ...]:
    market = get_market(market_id)
    if market.status != "research":
        raise ValueError(f"Market {market_id} is planned and has no enabled feature contract")
    try:
        return _REQUIREMENTS[market_id]
    except KeyError as exc:
        raise ValueError(f"Market {market_id} has no reviewed feature contract") from exc

def validate_market_feature_inputs(
    market_id: str,
    observations: Iterable[Mapping[str, object]],
    *,
    target_match_id: str,
    home_team_id: str,
    away_team_id: str,
    competition_id: str,
) -> dict[str, object]:
    """Validate selected observations against exact target entity identities.

    Structural completeness is not production readiness or a source-rights decision.
    """
    for name, value in (("target_match_id", target_match_id), ("home_team_id", home_team_id),
                        ("away_team_id", away_team_id), ("competition_id", competition_id)):
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{name} must be non-empty")
    if home_team_id == away_team_id:
        raise ValueError("home_team_id and away_team_id must differ")
    requirements = requirements_for_market(market_id)
    required = {(r.feature_key, r.domain, r.scope_type): r for r in requirements}
    scope_ids = {"home": home_team_id, "away": away_team_id, "competition": competition_id}
    found = {}
    rejected: list[dict[str, str]] = []
    for index, row in enumerate(observations):
        if not isinstance(row, Mapping):
            raise ValueError(f"observations[{index}] must be a mapping")
        domain, feature, scope_type, scope_id = (
            row.get("domain"), row.get("feature_key"), row.get("scope_type"), row.get("scope_id")
        )
        if not all(isinstance(v, str) and v.strip() for v in (domain, feature, scope_type, scope_id)):
            raise ValueError(f"observations[{index}] has malformed feature identity")
        if row.get("target_match_id") != target_match_id:
            rejected.append({"feature_key": feature, "reason": "target match identity mismatch"})
            continue
        if domain in {"in_play_odds", "match_events"}:
            rejected.append({"feature_key": feature, "reason": "in-play/event phase not valid for pre-match feature contract"})
            continue
        key = (feature, domain, scope_type)
        requirement = required.get(key)
        if requirement is None:
            rejected.append({"feature_key": feature, "reason": "not declared by this market's feature contract"})
            continue
        if scope_id != scope_ids[requirement.scope_role]:
            rejected.append({"feature_key": feature, "reason": "entity scope does not match target fixture"})
            continue
        if key in found:
            raise ValueError(f"duplicate market feature input: {feature}/{scope_type}")
        value = row.get("value")
        if value is None:
            rejected.append({"feature_key": feature, "reason": "required observation value is missing"})
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"feature {feature} must have a numeric value")
        if value < 0:
            raise ValueError(f"feature {feature} cannot be negative")
        found[key] = row
    missing = [
        {"feature_key": r.feature_key, "domain": r.domain, "scope_type": r.scope_type}
        for key, r in required.items() if key not in found
    ]
    return {
        "market_id": market_id, "feature_contract_version": "market-inputs-v1",
        "valid": not missing, "production_ready": False,
        "required_count": len(required), "accepted_count": len(found),
        "missing": missing, "rejected": rejected,
        "accepted_observation_ids": sorted(
            str(row["observation_id"]) for row in found.values()
            if isinstance(row.get("observation_id"), str)
        ),
    }
