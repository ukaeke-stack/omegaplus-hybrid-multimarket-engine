"""Fail-closed reconciliation of independent full-time result records.

This module checks configured source identities and cross-source agreement. It
does not authenticate HTTP responses, provider accounts, signatures, or source
ownership; adapters must establish those properties before constructing records.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
from types import MappingProxyType
from typing import Iterable, Mapping

from omegaplus_engine.data.ingest import MatchRecord


def _utc(value: datetime, name: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")
    return value.astimezone(timezone.utc)


@dataclass(frozen=True, slots=True)
class ResultSourceTrustPolicy:
    """Operator-configured allowlist for independent result source identifiers."""

    trusted_source_ids: frozenset[str]
    minimum_independent_sources: int = 2
    policy_version: str = "result-source-trust-v1"
    source_independence_groups: Mapping[str, str] | None = None

    def __post_init__(self) -> None:
        raw_sources = tuple(self.trusted_source_ids)
        if any(not isinstance(item, str) or not item.strip() for item in raw_sources):
            raise ValueError("trusted_source_ids must contain non-empty source identifiers")
        sources = frozenset(item.strip() for item in raw_sources)
        if not sources or len(sources) != len(raw_sources):
            raise ValueError("trusted_source_ids must be unique after whitespace normalization")
        if isinstance(self.minimum_independent_sources, bool) or not isinstance(
            self.minimum_independent_sources, int
        ) or self.minimum_independent_sources < 2:
            raise ValueError("minimum_independent_sources must be an integer of at least 2")
        if self.minimum_independent_sources > len(sources):
            raise ValueError("minimum_independent_sources exceeds the trusted source count")
        if not isinstance(self.policy_version, str) or not self.policy_version.strip():
            raise ValueError("policy_version must be non-empty")
        groups = self.source_independence_groups
        if groups is None:
            raise ValueError(
                "source_independence_groups is required; feed IDs alone do not prove publisher independence"
            )
        if not isinstance(groups, Mapping):
            raise ValueError("source_independence_groups must be a mapping")
        normalized_groups: dict[str, str] = {}
        for source, group in groups.items():
            if not isinstance(source, str) or not source.strip():
                raise ValueError("source independence group source IDs must be non-empty strings")
            if not isinstance(group, str) or not group.strip():
                raise ValueError("source independence group IDs must be non-empty strings")
            normalized_source = source.strip()
            if normalized_source in normalized_groups:
                raise ValueError("source_independence_groups contains duplicate source IDs after normalization")
            normalized_groups[normalized_source] = group.strip()
        if set(normalized_groups) != set(sources):
            raise ValueError("source_independence_groups must map every trusted source exactly once")
        if len(set(normalized_groups.values())) < self.minimum_independent_sources:
            raise ValueError("source_independence_groups contains too few distinct groups")
        object.__setattr__(
            self, "source_independence_groups", MappingProxyType(normalized_groups)
        )
        object.__setattr__(self, "trusted_source_ids", sources)
        object.__setattr__(self, "policy_version", self.policy_version.strip())

    def independence_group_for(self, source_id: str) -> str:
        """Resolve the operator-declared publisher group for one source ID."""
        assert self.source_independence_groups is not None
        return self.source_independence_groups[source_id]


@dataclass(frozen=True, slots=True)
class VerifiedResultConsensus:
    """Canonical score record plus auditable source agreement metadata."""

    match_record: MatchRecord
    source_ids: tuple[str, ...]
    consensus_fingerprint: str
    policy_version: str
    source_independence_groups: tuple[tuple[str, str], ...] = ()


def reconcile_result_sources(
    records: Iterable[MatchRecord],
    policy: ResultSourceTrustPolicy,
) -> VerifiedResultConsensus:
    """Require independent configured sources to agree on exact fixture and score.

    The returned MatchRecord can be passed to ShadowForecastLedger's
    settle_from_match_record method. A caller-provided source allowlist is only
    as trustworthy as its configuration and ingestion adapters.
    """
    if not isinstance(policy, ResultSourceTrustPolicy):
        raise ValueError("policy must be a ResultSourceTrustPolicy")
    rows = tuple(records)
    if len(rows) < policy.minimum_independent_sources:
        raise ValueError(
            f"at least {policy.minimum_independent_sources} independent result sources are required"
        )

    normalized = []
    seen_sources: set[str] = set()
    for index, record in enumerate(rows):
        if not isinstance(record, MatchRecord):
            raise ValueError(f"records[{index}] must be a MatchRecord")
        source = record.source
        if not isinstance(source, str) or not source.strip():
            raise ValueError(f"records[{index}].source must be non-empty")
        source = source.strip()
        if source not in policy.trusted_source_ids:
            raise ValueError(f"untrusted result source: {source}")
        if source in seen_sources:
            raise ValueError(f"duplicate independent result source: {source}")
        seen_sources.add(source)

        for name in ("match_id", "competition", "home_team", "away_team"):
            value = getattr(record, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"records[{index}].{name} must be non-empty")
        for name in ("home_goals", "away_goals"):
            value = getattr(record, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"records[{index}].{name} must be a non-negative integer")
        kickoff = _utc(record.kickoff_utc, f"records[{index}].kickoff_utc")
        retrieved = _utc(record.retrieved_at_utc, f"records[{index}].retrieved_at_utc")
        if retrieved < kickoff:
            raise ValueError(f"records[{index}] was retrieved before fixture kickoff")
        normalized.append((record, source, kickoff, retrieved))

    if len(seen_sources) < policy.minimum_independent_sources:
        raise ValueError("insufficient independent result sources")
    independence_groups = {
        policy.independence_group_for(source) for source in seen_sources
    }
    if len(independence_groups) < policy.minimum_independent_sources:
        raise ValueError("result records do not represent enough independent publisher groups")

    first, first_source, first_kickoff, _ = normalized[0]
    fixture_identity = (
        first.match_id.strip(), first.competition.strip(),
        first.home_team.strip(), first.away_team.strip(), first_kickoff,
    )
    score = (first.home_goals, first.away_goals)
    for record, source, kickoff, _ in normalized[1:]:
        identity = (
            record.match_id.strip(), record.competition.strip(),
            record.home_team.strip(), record.away_team.strip(), kickoff,
        )
        if identity != fixture_identity:
            raise ValueError(f"result sources disagree on fixture identity: {first_source} vs {source}")
        if (record.home_goals, record.away_goals) != score:
            raise ValueError(f"result sources disagree on full-time score: {first_source} vs {source}")

    source_ids = tuple(sorted(seen_sources))
    latest_retrieval = max(item[3] for item in normalized)
    payload = {
        "policy_version": policy.policy_version,
        "fixture": {
            "match_id": fixture_identity[0],
            "competition": fixture_identity[1],
            "home_team": fixture_identity[2],
            "away_team": fixture_identity[3],
            "kickoff_utc": first_kickoff.isoformat().replace("+00:00", "Z"),
            "home_goals": score[0],
            "away_goals": score[1],
        },
        "sources": [
            {
                "source_id": source,
                "independence_group": policy.independence_group_for(source),
                "retrieved_at_utc": retrieved.isoformat().replace("+00:00", "Z"),
            }
            for _, source, _, retrieved in sorted(normalized, key=lambda item: item[1])
        ],
    }
    fingerprint = "sha256:" + hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    ).hexdigest()
    canonical = MatchRecord(
        match_id=fixture_identity[0],
        kickoff_utc=first_kickoff,
        competition=fixture_identity[1],
        home_team=fixture_identity[2],
        away_team=fixture_identity[3],
        home_goals=score[0],
        away_goals=score[1],
        source=f"consensus:{fingerprint}",
        retrieved_at_utc=latest_retrieval,
    )
    return VerifiedResultConsensus(
        match_record=canonical,
        source_ids=source_ids,
        consensus_fingerprint=fingerprint,
        policy_version=policy.policy_version,
        source_independence_groups=tuple(
            sorted((source, policy.independence_group_for(source)) for source in source_ids)
        ),
    )
