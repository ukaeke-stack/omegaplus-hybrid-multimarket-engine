"""Research labels derived from verified per-fixture statistic observations.

These labels are distinct from pre-match feature inputs. The adapter requires a
single coherent retrieval-time snapshot and rejects missing or ambiguous counts.
It does not infer bookmaker-specific settlement rules from provider statistics.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation


SUPPORTED_STATISTIC_METRICS = frozenset({
    "total_shots",
    "shots_on_target",
    "shots_off_target",
    "blocked_shots",
    "corners",
    "yellow_cards",
    "red_cards",
    "fouls",
    "offsides",
    "goalkeeper_saves",
})
SUPPORTED_PERIOD = "full_time"
SUPPORTED_SETTLEMENT = "provider_full_time_statistic_count"
SUPPORTED_EVENT_SCOPE = "match"


class InsufficientStatisticEvidence(ValueError):
    """Raised when a fixture snapshot cannot settle a statistic market label."""


@dataclass(frozen=True, slots=True)
class StatisticMarketContract:
    metric_code: str
    selection: str
    line: str
    aggregation_scope: str
    team_id: int | None = None
    period: str = SUPPORTED_PERIOD
    settlement_rules: str = SUPPORTED_SETTLEMENT
    event_scope: str = SUPPORTED_EVENT_SCOPE


@dataclass(frozen=True, slots=True)
class StatisticMarketTarget:
    fixture_id: str
    contract: StatisticMarketContract
    observed_value: int
    target: bool
    retrieved_at_utc: str


def _line(value: str) -> Decimal:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("market line must be a non-empty numeric string")
    try:
        parsed = Decimal(value.strip())
    except InvalidOperation as exc:
        raise ValueError("market line must be a finite half-goal value") from exc
    if not parsed.is_finite() or parsed < 0 or parsed % 1 != Decimal("0.5"):
        raise ValueError("only finite half-goal statistic lines are supported")
    return parsed


def derive_statistic_market_target(
    observations: Sequence[Mapping[str, object]],
    contract: StatisticMarketContract,
) -> StatisticMarketTarget:
    """Settle one research target from a coherent API-Football statistics snapshot."""
    if not isinstance(contract, StatisticMarketContract):
        raise ValueError("contract must be a StatisticMarketContract")
    if not isinstance(contract.metric_code, str) or contract.metric_code not in SUPPORTED_STATISTIC_METRICS:
        raise ValueError("unsupported statistic metric code")
    if contract.selection not in {"over", "under"}:
        raise ValueError("selection must be over or under")
    if contract.aggregation_scope not in {"match_total", "team_total"}:
        raise ValueError("aggregation_scope must be match_total or team_total")
    if contract.period != SUPPORTED_PERIOD:
        raise ValueError("unsupported statistic period")
    if contract.settlement_rules != SUPPORTED_SETTLEMENT:
        raise ValueError("unsupported statistic settlement rules")
    if contract.event_scope != SUPPORTED_EVENT_SCOPE:
        raise ValueError("unsupported statistic event scope")
    if contract.aggregation_scope == "match_total" and contract.team_id is not None:
        raise ValueError("match_total contracts must not specify team_id")
    if contract.aggregation_scope == "team_total" and (
        isinstance(contract.team_id, bool)
        or not isinstance(contract.team_id, int)
        or contract.team_id <= 0
    ):
        raise ValueError("team_total contracts require a positive team_id")
    line = _line(contract.line)
    if not isinstance(observations, Sequence) or isinstance(observations, (str, bytes, bytearray)) or not observations:
        raise InsufficientStatisticEvidence("statistics snapshot is empty")

    fixture_ids: set[str] = set()
    retrieved_times: set[str] = set()
    teams: dict[int, dict[str, list[int | None]]] = {}
    for index, row in enumerate(observations):
        if not isinstance(row, Mapping):
            raise ValueError(f"observation {index} must be a mapping")
        fixture_id = row.get("fixture_id")
        source = row.get("source")
        team_id = row.get("team_id")
        metric = row.get("metric_code")
        numeric = row.get("numeric_value")
        retrieved = row.get("retrieved_at_utc")
        if not isinstance(fixture_id, str) or not fixture_id.strip():
            raise ValueError(f"observation {index} has an invalid fixture_id")
        if source != "api-football":
            raise ValueError("statistic observations must retain API-Football provenance")
        if isinstance(team_id, bool) or not isinstance(team_id, int) or team_id <= 0:
            raise ValueError(f"observation {index} has an invalid team_id")
        if not isinstance(retrieved, str) or not retrieved.strip():
            raise ValueError(f"observation {index} has an invalid retrieval timestamp")
        try:
            parsed_retrieved = datetime.fromisoformat(retrieved.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError(f"observation {index} has an invalid retrieval timestamp") from exc
        if parsed_retrieved.tzinfo is None or parsed_retrieved.utcoffset() is None:
            raise ValueError(f"observation {index} retrieval timestamp must be timezone-aware")
        if metric is not None and not isinstance(metric, str):
            raise ValueError(f"observation {index} has an invalid metric_code")
        if numeric is not None and (
            isinstance(numeric, bool) or not isinstance(numeric, int) or numeric < 0
        ):
            raise ValueError(f"observation {index} has an invalid numeric_value")
        fixture_ids.add(fixture_id)
        retrieved_times.add(retrieved)
        if metric is not None:
            teams.setdefault(team_id, {}).setdefault(metric, []).append(numeric)

    if len(fixture_ids) != 1:
        raise InsufficientStatisticEvidence("statistics snapshot contains multiple fixtures")
    if len(retrieved_times) != 1:
        raise InsufficientStatisticEvidence("statistics observations do not share one retrieval timestamp")
    if contract.aggregation_scope == "match_total":
        if len(teams) != 2:
            raise InsufficientStatisticEvidence("match_total requires statistics for exactly two teams")
        selected_team_ids = sorted(teams)
    else:
        if contract.team_id not in teams:
            raise InsufficientStatisticEvidence("requested team is absent from the statistics snapshot")
        selected_team_ids = [contract.team_id]

    values: list[int] = []
    for team_id in selected_team_ids:
        metrics = teams[team_id]
        found = metrics.get(contract.metric_code)
        if found is None:
            raise InsufficientStatisticEvidence(
                f"missing {contract.metric_code} observation for team {team_id}"
            )
        if len(found) != 1:
            raise InsufficientStatisticEvidence(
                f"ambiguous {contract.metric_code} observations for team {team_id}"
            )
        if found[0] is None:
            raise InsufficientStatisticEvidence(
                f"{contract.metric_code} is null for team {team_id}"
            )
        values.append(found[0])

    observed = sum(values)
    target = observed > line if contract.selection == "over" else observed < line
    return StatisticMarketTarget(
        fixture_id=next(iter(fixture_ids)),
        contract=contract,
        observed_value=observed,
        target=bool(target),
        retrieved_at_utc=next(iter(retrieved_times)),
    )


def derive_statistic_market_targets(
    observations: Sequence[Mapping[str, object]],
    *,
    contracts: tuple[StatisticMarketContract, ...],
) -> tuple[StatisticMarketTarget, ...]:
    """Derive multiple independent statistic-market labels from one snapshot."""
    if not isinstance(contracts, tuple) or not contracts:
        raise ValueError("contracts must be a non-empty tuple")
    if any(not isinstance(item, StatisticMarketContract) for item in contracts):
        raise ValueError("contracts entries must be StatisticMarketContract values")
    if len(set(contracts)) != len(contracts):
        raise ValueError("duplicate statistic market contracts are not allowed")
    return tuple(
        derive_statistic_market_target(observations, contract)
        for contract in contracts
    )
