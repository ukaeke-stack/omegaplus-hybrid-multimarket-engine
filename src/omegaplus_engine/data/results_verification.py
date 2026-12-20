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
import re
from typing import Iterable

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

    def __post_init__(self) -> None:
        if isinstance(self.trusted_source_ids, (str, bytes, bytearray)):
            raise ValueError("trusted_source_ids must be a collection, not a scalar string")
        try:
            raw_sources = tuple(self.trusted_source_ids)
        except TypeError as exc:
            raise ValueError("trusted_source_ids must be an iterable of source identifiers") from exc
        if not raw_sources or any(
            not isinstance(item, str) or not item.strip() for item in raw_sources
        ):
            raise ValueError("trusted_source_ids must contain non-empty source identifiers")
        normalized_sources = tuple(item.strip() for item in raw_sources)
        sources = frozenset(normalized_sources)
        if len(sources) != len(normalized_sources):
            raise ValueError("trusted_source_ids must be unique after whitespace normalization")
        if isinstance(self.minimum_independent_sources, bool) or not isinstance(
            self.minimum_independent_sources, int
        ) or self.minimum_independent_sources < 2:
            raise ValueError("minimum_independent_sources must be an integer of at least 2")
        if self.minimum_independent_sources > len(sources):
            raise ValueError("minimum_independent_sources exceeds the trusted source count")
        if (
            not isinstance(self.policy_version, str)
            or not self.policy_version.strip()
            or self.policy_version != self.policy_version.strip()
        ):
            raise ValueError("policy_version must be non-empty and trimmed")
        object.__setattr__(self, "trusted_source_ids", sources)


@dataclass(frozen=True, slots=True)
class VerifiedResultConsensus:
    """Canonical score plus the source records used to derive its fingerprint.

    Construction verifies internal consistency and recomputes the digest from
    the retained evidence. It does not authenticate provider ownership or data.
    """

    match_record: MatchRecord
    source_ids: tuple[str, ...]
    consensus_fingerprint: str
    policy_version: str
    evidence_records: tuple[MatchRecord, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.match_record, MatchRecord):
            raise ValueError("match_record must be a MatchRecord")
        canonical_kickoff = _utc(self.match_record.kickoff_utc, "match_record.kickoff_utc")
        canonical_retrieval = _utc(
            self.match_record.retrieved_at_utc, "match_record.retrieved_at_utc"
        )
        if canonical_retrieval < canonical_kickoff:
            raise ValueError("canonical match_record retrieval must not precede kickoff")
        if (
            not isinstance(self.consensus_fingerprint, str)
            or re.fullmatch(r"sha256:[0-9a-f]{64}", self.consensus_fingerprint) is None
        ):
            raise ValueError("consensus_fingerprint must be a SHA-256 fingerprint")
        if (
            not isinstance(self.policy_version, str)
            or not self.policy_version.strip()
            or self.policy_version != self.policy_version.strip()
        ):
            raise ValueError("policy_version must be non-empty and trimmed")
        if not isinstance(self.evidence_records, tuple) or len(self.evidence_records) < 2:
            raise ValueError("evidence_records must be a tuple containing at least two source records")

        normalized = []
        for index, record in enumerate(self.evidence_records):
            if not isinstance(record, MatchRecord):
                raise ValueError(f"evidence_records[{index}] must be a MatchRecord")
            source = record.source
            if not isinstance(source, str) or not source.strip() or source != source.strip():
                raise ValueError("evidence source identifiers must be non-empty and trimmed")
            for name in ("match_id", "competition", "home_team", "away_team"):
                value = getattr(record, name)
                if not isinstance(value, str) or not value.strip():
                    raise ValueError(f"evidence_records[{index}].{name} must be non-empty")
            for name in ("home_goals", "away_goals"):
                value = getattr(record, name)
                if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                    raise ValueError(f"evidence_records[{index}].{name} must be a non-negative integer")
            kickoff = _utc(record.kickoff_utc, f"evidence_records[{index}].kickoff_utc")
            retrieved = _utc(record.retrieved_at_utc, f"evidence_records[{index}].retrieved_at_utc")
            if retrieved < kickoff:
                raise ValueError("evidence record retrieval must not precede kickoff")
            normalized.append((record, source, kickoff, retrieved))

        evidence_sources = tuple(sorted(item[1] for item in normalized))
        if (
            not isinstance(self.source_ids, tuple)
            or self.source_ids != evidence_sources
            or len(set(evidence_sources)) != len(evidence_sources)
        ):
            raise ValueError("source_ids must exactly match unique evidence source identifiers")

        first, first_source, kickoff, _ = normalized[0]
        identity = (
            first.match_id.strip(), first.competition.strip(),
            first.home_team.strip(), first.away_team.strip(), kickoff,
        )
        score = (first.home_goals, first.away_goals)
        for record, source, source_kickoff, _ in normalized[1:]:
            other_identity = (
                record.match_id.strip(), record.competition.strip(),
                record.home_team.strip(), record.away_team.strip(), source_kickoff,
            )
            if other_identity != identity:
                raise ValueError(f"evidence sources disagree on fixture identity: {first_source} vs {source}")
            if (record.home_goals, record.away_goals) != score:
                raise ValueError(f"evidence sources disagree on full-time score: {first_source} vs {source}")

        latest_retrieval = max(item[3] for item in normalized)
        payload = {
            "policy_version": self.policy_version,
            "fixture": {
                "match_id": identity[0],
                "competition": identity[1],
                "home_team": identity[2],
                "away_team": identity[3],
                "kickoff_utc": kickoff.isoformat().replace("+00:00", "Z"),
                "home_goals": score[0],
                "away_goals": score[1],
            },
            "sources": [
                {
                    "source_id": source,
                    "retrieved_at_utc": retrieved.isoformat().replace("+00:00", "Z"),
                }
                for _, source, _, retrieved in sorted(normalized, key=lambda item: item[1])
            ],
        }
        expected_fingerprint = "sha256:" + hashlib.sha256(
            json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
        ).hexdigest()
        if self.consensus_fingerprint != expected_fingerprint:
            raise ValueError("consensus fingerprint does not match retained source evidence")

        expected_record = MatchRecord(
            match_id=identity[0],
            kickoff_utc=kickoff,
            competition=identity[1],
            home_team=identity[2],
            away_team=identity[3],
            home_goals=score[0],
            away_goals=score[1],
            source=f"consensus:{expected_fingerprint}",
            retrieved_at_utc=latest_retrieval,
        )
        if self.match_record != expected_record:
            raise ValueError("canonical match_record does not match retained source evidence")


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
    if isinstance(records, (str, bytes, bytearray)):
        raise ValueError("records must be an iterable of MatchRecord objects, not scalar text")
    try:
        rows = tuple(records)
    except TypeError as exc:
        raise ValueError("records must be an iterable of MatchRecord objects") from exc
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
        evidence_records=tuple(item[0] for item in sorted(normalized, key=lambda item: item[1])),
    )
