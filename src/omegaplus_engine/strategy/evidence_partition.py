"""Fixture-level independence checks for strategy promotion evidence.

Dataset fingerprints alone cannot prove that rolling research, protected
holdout, and prospective shadow fixtures are disjoint. This module requires
explicit canonical fixture IDs and verifies the partition before allowing the
ordinary promotion assessment to qualify for human review.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from typing import Iterable

from omegaplus_engine.strategy.promotion import (
    IndependentValidationEvidence,
    PromotionPolicy,
    ProspectiveShadowEvidence,
    assess_promotion_eligibility,
)


def _ids(values: Iterable[str], name: str) -> tuple[str, ...]:
    if isinstance(values, (str, bytes)):
        raise ValueError(f"{name} must be an iterable of fixture IDs, not a string")
    try:
        result = tuple(values)
    except TypeError as exc:
        raise ValueError(f"{name} must be an iterable of fixture IDs") from exc
    if not result:
        raise ValueError(f"{name} must not be empty")
    if any(not isinstance(value, str) or not value.strip() for value in result):
        raise ValueError(f"{name} must contain non-empty string fixture IDs")
    if len(result) != len(set(result)):
        raise ValueError(f"{name} must not contain duplicate fixture IDs")
    return tuple(sorted(result))


@dataclass(frozen=True, slots=True)
class FixturePartitionManifest:
    """Canonical fixture identities for three independent evidence partitions."""

    research_training_ids: tuple[str, ...]
    protected_holdout_ids: tuple[str, ...]
    shadow_forecast_ids: tuple[str, ...]
    shadow_settled_ids: tuple[str, ...]

    def __post_init__(self) -> None:
        for field in (
            "research_training_ids", "protected_holdout_ids",
            "shadow_forecast_ids", "shadow_settled_ids",
        ):
            object.__setattr__(self, field, _ids(getattr(self, field), field))
        forecast = set(self.shadow_forecast_ids)
        settled = set(self.shadow_settled_ids)
        if not settled.issubset(forecast):
            raise ValueError("shadow_settled_ids must be a subset of shadow_forecast_ids")
        partitions = {
            "research_training": set(self.research_training_ids),
            "protected_holdout": set(self.protected_holdout_ids),
            "shadow_forecast": forecast,
        }
        names = tuple(partitions)
        for index, left_name in enumerate(names):
            for right_name in names[index + 1:]:
                overlap = partitions[left_name] & partitions[right_name]
                if overlap:
                    raise ValueError(
                        f"fixture leakage between {left_name} and {right_name}: "
                        f"{len(overlap)} overlapping fixture IDs"
                    )

    def fingerprint(self) -> str:
        payload = {
            "research_training_ids": self.research_training_ids,
            "protected_holdout_ids": self.protected_holdout_ids,
            "shadow_forecast_ids": self.shadow_forecast_ids,
            "shadow_settled_ids": self.shadow_settled_ids,
        }
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
        return "sha256:" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def validate_sample_counts(
        self,
        holdout: IndependentValidationEvidence,
        shadow: ProspectiveShadowEvidence,
    ) -> None:
        if len(self.protected_holdout_ids) != holdout.sample_size:
            raise ValueError("protected holdout fixture count does not match holdout sample_size")
        if len(self.shadow_forecast_ids) != shadow.forecast_count:
            raise ValueError("shadow fixture count does not match shadow forecast_count")
        if len(self.shadow_settled_ids) != shadow.settled_count:
            raise ValueError("settled shadow fixture count does not match shadow settled_count")


def assess_promotion_eligibility_with_partitions(
    candidate_id: str,
    research_evidence: dict,
    holdout: IndependentValidationEvidence,
    shadow: ProspectiveShadowEvidence,
    policy: PromotionPolicy,
    partitions: FixturePartitionManifest,
) -> dict:
    """Require fixture-level disjointness before evaluating statistical gates."""
    if not isinstance(partitions, FixturePartitionManifest):
        raise ValueError("a verified FixturePartitionManifest is required")
    partitions.validate_sample_counts(holdout, shadow)
    result = assess_promotion_eligibility(
        candidate_id, research_evidence, holdout, shadow, policy,
    )
    result["fixture_partition_fingerprint"] = partitions.fingerprint()
    result["fixture_partition_verified"] = True
    # Re-fingerprint the complete assessment after adding partition evidence.
    result.pop("assessment_fingerprint", None)
    canonical = json.dumps(result, sort_keys=True, separators=(",", ":"), allow_nan=False)
    result["assessment_fingerprint"] = "sha256:" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return result
