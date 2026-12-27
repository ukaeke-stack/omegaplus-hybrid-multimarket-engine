"""Deterministic bookmaker-market discovery and prioritization primitives.

Provider adapters are injected by deployments. This module never scrapes a site,
opens an account, or assumes that similarly named markets share settlement rules.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation
import hashlib
import json
import math
import re
from collections import defaultdict
from collections.abc import Iterable


_TOKEN = re.compile(r"[^a-z0-9]+")
_NUMERIC_LINE = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)$")


def _token(value: str) -> str:
    return _TOKEN.sub("_", value.strip().lower()).strip("_")


def _canonical_line(value: str | None) -> str:
    """Normalize numeric provider lines without enumerating allowed thresholds.

    Numeric formatting variants such as 20.50 and 20.5 describe the same line.
    Non-numeric provider labels remain distinct normalized text contracts.
    """
    if value is None or not value.strip():
        return ""
    raw = value.strip()
    if _NUMERIC_LINE.fullmatch(raw):
        try:
            number = Decimal(raw)
        except InvalidOperation:
            return _token(raw)
        if number.is_finite():
            return format(number.normalize(), "f")
    return _token(raw)


@dataclass(frozen=True, slots=True)
class ProviderMarketOffer:
    provider: str
    external_market_id: str
    event_scope: str
    family: str
    selection_schema: tuple[str, ...]
    line: str | None
    period: str
    settlement_rules: str
    source_authorized: bool
    data_coverage: float
    settlement_reliability: float
    sample_size: int
    source_quality: float
    competition_coverage: float
    usefulness: float
    resource_cost: float
    # Timestamp supplied by the provider adapter from source metadata; never synthesize it.
    source_observed_at: datetime | None = None
    competition: str | None = None

    def __post_init__(self) -> None:
        if self.source_observed_at is not None and (
            not isinstance(self.source_observed_at, datetime)
            or self.source_observed_at.tzinfo is None
            or self.source_observed_at.utcoffset() is None
        ):
            raise ValueError("source_observed_at must be timezone-aware")
        if self.competition is not None and (
            not isinstance(self.competition, str) or not self.competition.strip()
        ):
            raise ValueError("competition must be None or a non-empty string")
        for name in ("provider", "external_market_id", "event_scope", "family", "period", "settlement_rules"):
            if not getattr(self, name).strip():
                raise ValueError(f"{name} must be non-empty")
        if self.line is not None and (not isinstance(self.line, str) or not self.line.strip()):
            raise ValueError("line must be None or a non-empty provider line string")
        if not self.selection_schema or len(set(self.selection_schema)) != len(self.selection_schema):
            raise ValueError("selection_schema must contain unique selections")
        for name in ("data_coverage", "settlement_reliability", "source_quality", "competition_coverage", "usefulness"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not 0 <= value <= 1:
                raise ValueError(f"{name} must be between 0 and 1")
        if isinstance(self.sample_size, bool) or not isinstance(self.sample_size, int) or self.sample_size < 0:
            raise ValueError("sample_size must be a non-negative integer")
        if isinstance(self.resource_cost, bool) or not isinstance(self.resource_cost, (int, float)) or not math.isfinite(self.resource_cost) or self.resource_cost < 0:
            raise ValueError("resource_cost must be finite and non-negative")


@dataclass(frozen=True, slots=True)
class DiscoveredMarket:
    contract_id: str
    canonical_contract: str
    offers: tuple[ProviderMarketOffer, ...]
    score: float
    eligible: bool
    rejection_reasons: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class DiscoveryPolicy:
    minimum_data_coverage: float = 0.70
    minimum_settlement_reliability: float = 0.98
    minimum_sample_size: int = 500
    minimum_source_quality: float = 0.80
    minimum_competition_coverage: float = 0.30
    maximum_resource_cost: float = 100.0
    authorized_providers: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        for name in ("minimum_data_coverage", "minimum_settlement_reliability", "minimum_source_quality", "minimum_competition_coverage"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 1:
                raise ValueError(f"{name} must be between 0 and 1")
        if self.minimum_sample_size < 1 or self.maximum_resource_cost < 0:
            raise ValueError("invalid discovery resource/sample threshold")
        if any(not provider.strip() for provider in self.authorized_providers):
            raise ValueError("authorized provider identifiers must be non-empty")


def canonical_contract(offer: ProviderMarketOffer) -> str:
    """Fingerprint the full settlement contract; provider labels/IDs are excluded."""
    payload = {
        "event_scope": _token(offer.event_scope),
        "family": _token(offer.family),
        "selection_schema": sorted(_token(x) for x in offer.selection_schema),
        "line": _canonical_line(offer.line),
        "period": _token(offer.period),
        "settlement_rules": _token(offer.settlement_rules),
    }
    return json.dumps(payload, sort_keys=True, separators=(",", ":"))


def _contract_id(contract: str) -> str:
    return "market_" + hashlib.sha256(contract.encode("utf-8")).hexdigest()[:20]


def discover_markets(
    offers: Iterable[ProviderMarketOffer],
    *,
    policy: DiscoveryPolicy = DiscoveryPolicy(),
) -> tuple[DiscoveredMarket, ...]:
    """Deduplicate equivalent provider offers and rank contracts deterministically.

    Unlicensed sources and contracts with weak data/settlement evidence are retained
    as rejected discoveries for auditability, never marked eligible.
    """
    grouped: dict[str, list[ProviderMarketOffer]] = defaultdict(list)
    for offer in offers:
        grouped[canonical_contract(offer)].append(offer)

    discovered: list[DiscoveredMarket] = []
    for contract, rows in grouped.items():
        reasons: list[str] = []
        trusted_rows = [
            row for row in rows
            if row.source_authorized and row.provider in policy.authorized_providers
        ]
        if not trusted_rows:
            reasons.append("provider_not_in_admin_allowlist")
        evidence_rows = trusted_rows or rows
        coverage = min(row.data_coverage for row in evidence_rows)
        reliability = min(row.settlement_reliability for row in evidence_rows)
        sample_size = max(row.sample_size for row in evidence_rows)
        quality = min(row.source_quality for row in evidence_rows)
        competition = min(row.competition_coverage for row in evidence_rows)
        cost = min(row.resource_cost for row in evidence_rows)
        usefulness = max(row.usefulness for row in evidence_rows)
        if coverage < policy.minimum_data_coverage:
            reasons.append("insufficient_data_coverage")
        if reliability < policy.minimum_settlement_reliability:
            reasons.append("unreliable_settlement")
        if sample_size < policy.minimum_sample_size:
            reasons.append("insufficient_sample_size")
        if quality < policy.minimum_source_quality:
            reasons.append("low_source_quality")
        if competition < policy.minimum_competition_coverage:
            reasons.append("insufficient_competition_coverage")
        if cost > policy.maximum_resource_cost:
            reasons.append("resource_budget_exceeded")
        score = (
            0.25 * coverage + 0.25 * reliability + 0.15 * quality
            + 0.15 * competition + 0.15 * usefulness
            + 0.05 * min(sample_size / max(policy.minimum_sample_size, 1), 2.0) / 2.0
        ) / (1.0 + cost / max(policy.maximum_resource_cost, 1.0))
        discovered.append(DiscoveredMarket(
            contract_id=_contract_id(contract),
            canonical_contract=contract,
            offers=tuple(sorted(rows, key=lambda row: (row.provider, row.external_market_id))),
            score=round(score, 8),
            eligible=not reasons,
            rejection_reasons=tuple(reasons),
        ))
    return tuple(sorted(discovered, key=lambda item: (-item.eligible, -item.score, item.contract_id)))
