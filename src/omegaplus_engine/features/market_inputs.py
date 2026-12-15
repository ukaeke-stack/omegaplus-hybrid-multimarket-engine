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


# Only the currently designated research market has an input contract.
# Planned markets intentionally have no requirements until separately reviewed.
_REQUIREMENTS: dict[str, tuple[FeatureRequirement, ...]] = {
    "over_2_5": (
        FeatureRequirement("home_goals_for_avg", "team_statistics", "team"),
        FeatureRequirement("home_goals_against_avg", "team_statistics", "team"),
        FeatureRequirement("away_goals_for_avg", "team_statistics", "team"),
        FeatureRequirement("away_goals_against_avg", "team_statistics", "team"),
        FeatureRequirement("competition_goals_per_match", "team_statistics", "competition"),
    )
}


def requirements_for_market(market_id: str) -> tuple[FeatureRequirement, ...]:
    """Return the reviewed feature contract for an enabled research market."""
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
) -> dict[str, object]:
    """Validate a selected, provenance-preserving observation collection.

    This validates structural coverage only. It does not calculate features,
    approve source rights, or claim the market is ready for production.
    """
    requirements = requirements_for_market(market_id)
    required = {(item.feature_key, item.domain, item.scope_type): item for item in requirements}
    found: dict[tuple[str, str, str], Mapping[str, object]] = {}
    rejected: list[dict[str, str]] = []
    for index, row in enumerate(observations):
        if not isinstance(row, Mapping):
            raise ValueError(f"observations[{index}] must be a mapping")
        domain = row.get("domain")
        feature_key = row.get("feature_key")
        scope_type = row.get("scope_type")
        scope_id = row.get("scope_id")
        if not all(isinstance(value, str) and value.strip()
                   for value in (domain, feature_key, scope_type, scope_id)):
            raise ValueError(f"observations[{index}] has malformed feature identity")
        if domain == "in_play_odds" or domain == "match_events":
            rejected.append({"feature_key": feature_key, "reason": "in-play/event phase not valid for pre-match feature contract"})
            continue
        key = (feature_key, domain, scope_type)
        if key not in required:
            rejected.append({"feature_key": feature_key, "reason": "not declared by this market's feature contract"})
            continue
        if key in found:
            raise ValueError(f"duplicate market feature input: {feature_key}/{scope_type}")
        value = row.get("value")
        if value is None:
            rejected.append({"feature_key": feature_key, "reason": "required observation value is missing"})
            continue
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            raise ValueError(f"feature {feature_key} must have a numeric value")
        if feature_key.endswith("_avg") and value < 0:
            raise ValueError(f"feature {feature_key} cannot be negative")
        found[key] = row

    missing = [
        {"feature_key": item.feature_key, "domain": item.domain, "scope_type": item.scope_type}
        for key, item in required.items() if key not in found
    ]
    return {
        "market_id": market_id,
        "feature_contract_version": "market-inputs-v1",
        "valid": not missing,
        "production_ready": False,
        "required_count": len(required),
        "accepted_count": len(found),
        "missing": missing,
        "rejected": rejected,
        "accepted_observation_ids": sorted(
            str(row["observation_id"]) for row in found.values()
            if isinstance(row.get("observation_id"), str)
        ),
    }
