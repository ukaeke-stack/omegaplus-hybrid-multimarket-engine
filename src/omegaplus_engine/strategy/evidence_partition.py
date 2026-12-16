"""Fixture-level independence checks bound to immutable registered research evidence.

Fixture IDs are checked against the actual rolling-origin evidence artifact in
the experiment registry. This proves internal consistency and disjointness; it
does not independently certify the provenance or authenticity of upstream data.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
from typing import Iterable, Mapping

from omegaplus_engine.strategy.promotion import (
    IndependentValidationEvidence,
    PromotionPolicy,
    ProspectiveShadowEvidence,
    assess_promotion_eligibility,
)
from omegaplus_engine.strategy.registry import ExperimentRegistry
from omegaplus_engine.strategy.shadow import ShadowForecastLedger


def _ids(values: Iterable[str], name: str, *, allow_empty: bool = False) -> tuple[str, ...]:
    if isinstance(values, (str, bytes)):
        raise ValueError(f"{name} must be an iterable of fixture IDs, not a string")
    try:
        result = tuple(values)
    except TypeError as exc:
        raise ValueError(f"{name} must be an iterable of fixture IDs") from exc
    if not result and not allow_empty:
        raise ValueError(f"{name} must not be empty")
    if any(not isinstance(value, str) or not value.strip() for value in result):
        raise ValueError(f"{name} must contain non-empty string fixture IDs")
    if len(result) != len(set(result)):
        raise ValueError(f"{name} must not contain duplicate fixture IDs")
    return tuple(sorted(result))


def _sha256_json(value: object) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return "sha256:" + hashlib.sha256(encoded.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class FixturePartitionManifest:
    """Canonical fixture IDs for research, protected holdout and shadow partitions.

    Research training and research evaluation IDs may overlap: in expanding
    rolling-origin evaluation, an earlier fold's evaluation fixtures can become
    training fixtures for a later fold. Both research sets must remain disjoint
    from the protected holdout and prospective shadow fixtures.
    """

    research_training_ids: tuple[str, ...]
    protected_holdout_ids: tuple[str, ...]
    shadow_forecast_ids: tuple[str, ...]
    shadow_settled_ids: tuple[str, ...]
    research_evaluation_ids: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        for field in (
            "research_training_ids", "protected_holdout_ids",
            "shadow_forecast_ids", "shadow_settled_ids",
        ):
            object.__setattr__(self, field, _ids(getattr(self, field), field))
        object.__setattr__(
            self, "research_evaluation_ids",
            _ids(self.research_evaluation_ids, "research_evaluation_ids", allow_empty=True),
        )
        research_sets = {
            "research_training": set(self.research_training_ids),
        }
        if self.research_evaluation_ids:
            research_sets["research_evaluation"] = set(self.research_evaluation_ids)
        protected = set(self.protected_holdout_ids)
        shadow = set(self.shadow_forecast_ids)
        for name, fixture_ids in research_sets.items():
            for other_name, other_ids in (("protected_holdout", protected), ("shadow_forecast", shadow)):
                overlap = fixture_ids & other_ids
                if overlap:
                    raise ValueError(
                        f"fixture leakage between {name} and {other_name}: "
                        f"{len(overlap)} overlapping fixture IDs"
                    )
        overlap = protected & shadow
        if overlap:
            raise ValueError(
                f"fixture leakage between protected_holdout and shadow_forecast: "
                f"{len(overlap)} overlapping fixture IDs"
            )
        if not set(self.shadow_settled_ids).issubset(shadow):
            raise ValueError("shadow_settled_ids must be a subset of shadow_forecast_ids")

    def fingerprint(self) -> str:
        payload = {
            "research_training_ids": self.research_training_ids,
            "research_evaluation_ids": self.research_evaluation_ids,
            "protected_holdout_ids": self.protected_holdout_ids,
            "shadow_forecast_ids": self.shadow_forecast_ids,
            "shadow_settled_ids": self.shadow_settled_ids,
        }
        return _sha256_json(payload)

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

    def validate_research_fixture_ids(self, evidence: Mapping) -> None:
        """Require exact ID-set equality with the persisted rolling-origin artifact."""
        if not self.research_evaluation_ids:
            raise ValueError("research_evaluation_ids are required for registry-bound promotion review")
        training_ids = _ids(evidence.get("training_fixture_ids", ()), "artifact training_fixture_ids")
        evaluation_ids = _ids(evidence.get("evaluation_fixture_ids", ()), "artifact evaluation_fixture_ids")
        if set(self.research_training_ids) != set(training_ids):
            raise ValueError("research training fixture IDs do not match the registered evidence artifact")
        if set(self.research_evaluation_ids) != set(evaluation_ids):
            raise ValueError("research evaluation fixture IDs do not match the registered evidence artifact")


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
    result.pop("assessment_fingerprint", None)
    result["assessment_fingerprint"] = _sha256_json(result)
    return result


def assess_registered_promotion_eligibility_with_partitions(
    registry: ExperimentRegistry,
    experiment_id: str,
    holdout: IndependentValidationEvidence,
    shadow_ledger: ShadowForecastLedger,
    policy: PromotionPolicy,
    partitions: FixturePartitionManifest,
) -> dict:
    """Assess only from an evaluated registry artifact and exact fixture partitions.

    The candidate fingerprint is computed from the frozen candidate manifest,
    including its declared code_version and parameters. It does not attest to
    the binary contents of an external runtime or prove upstream data provenance.
    """
    if not isinstance(registry, ExperimentRegistry):
        raise ValueError("registry must be an ExperimentRegistry")
    if not isinstance(experiment_id, str) or not experiment_id.strip():
        raise ValueError("experiment_id must be non-empty")
    if not isinstance(partitions, FixturePartitionManifest):
        raise ValueError("a verified FixturePartitionManifest is required")
    if not isinstance(shadow_ledger, ShadowForecastLedger):
        raise ValueError("a ShadowForecastLedger is required for registry-bound promotion review")
    if shadow_ledger.allows_unverified_settlement:
        raise PermissionError("promotion evidence cannot use a ledger configured for unverified settlement")
    stored = registry.get(experiment_id)
    if stored.get("status") != "evaluated":
        raise ValueError("promotion review requires a fully evaluated registered experiment")
    artifact = stored.get("evaluation_artifact")
    if not isinstance(artifact, Mapping) or not isinstance(artifact.get("evidence"), Mapping):
        raise ValueError("promotion review requires a persisted complete evaluation artifact")
    evidence = artifact["evidence"]
    if artifact.get("evidence_fingerprint") != evidence.get("evidence_fingerprint"):
        raise ValueError("registry artifact fingerprint does not match its persisted evidence")
    expected_artifact_id = "evaluation_" + hashlib.sha256(
        json.dumps(
            {"experiment_id": experiment_id, "evidence": evidence},
            sort_keys=True, separators=(",", ":"), allow_nan=False,
        ).encode("utf-8")
    ).hexdigest()[:24]
    if artifact.get("artifact_id") != expected_artifact_id:
        raise ValueError("registered evaluation artifact identity check failed")

    manifest = stored.get("manifest")
    candidate = manifest.get("candidate") if isinstance(manifest, Mapping) else None
    if not isinstance(candidate, Mapping):
        raise ValueError("registered experiment is missing its frozen candidate manifest")
    candidate_id = candidate.get("candidate_id")
    market_id = candidate.get("market_id")
    if (not isinstance(candidate_id, str) or not candidate_id.strip()
            or stored.get("candidate_id") != candidate_id
            or stored.get("market_id") != market_id):
        raise ValueError("registered candidate identity does not match its experiment record")
    if evidence.get("candidate_id") != candidate_id or evidence.get("market_id") != market_id:
        raise ValueError("persisted research evidence does not match the frozen candidate identity")
    registered_at = datetime.fromisoformat(stored["created_at_utc"].replace("Z", "+00:00")).astimezone(timezone.utc)
    if holdout.candidate_frozen_at_utc.astimezone(timezone.utc) != registered_at:
        raise ValueError("holdout candidate freeze timestamp must match registered experiment creation")
    if evidence.get("promotion_eligible") is not False:
        raise ValueError("registered research evidence must remain explicitly non-promotable")
    candidate_ids = evidence.get("candidate_ids")
    ranking = evidence.get("ranking")
    cohort_fingerprint = evidence.get("cohort_evidence_fingerprint")
    if not isinstance(candidate_ids, (list, tuple)) or not isinstance(ranking, (list, tuple)):
        raise ValueError("registered evidence is missing its cohort candidate manifest or ranking")
    if not isinstance(cohort_fingerprint, str) or len(cohort_fingerprint) != 71 or not cohort_fingerprint.startswith("sha256:"):
        raise ValueError("registered cohort evidence fingerprint is missing or invalid")
    if manifest.get("policy_version") != policy.policy_version:
        raise ValueError("promotion policy version does not match the registered experiment manifest")
    if manifest.get("dataset_fingerprint") != holdout.research_dataset_fingerprint:
        raise ValueError("holdout research dataset fingerprint does not match the registered manifest")
    candidate_payload = json.dumps(candidate, sort_keys=True, separators=(",", ":"), allow_nan=False)
    candidate_artifact_fingerprint = "sha256:" + hashlib.sha256(
        candidate_payload.encode("utf-8")
    ).hexdigest()
    shadow_bundle = shadow_ledger.build_evidence(
        market_id, candidate_id, benchmark_id=holdout.benchmark_id,
    )
    shadow = shadow_bundle["evidence"]
    if shadow.research_dataset_fingerprint != manifest.get("dataset_fingerprint"):
        raise ValueError("shadow research dataset fingerprint does not match the registered manifest")
    if shadow.candidate_artifact_fingerprint != candidate_artifact_fingerprint:
        raise ValueError("shadow ledger candidate artifact does not match the frozen research candidate")
    if shadow.candidate_frozen_at_utc.astimezone(timezone.utc) != registered_at:
        raise ValueError("shadow candidate freeze timestamp must match registered experiment creation")
    if set(partitions.shadow_forecast_ids) != set(shadow_bundle["forecast_fixture_ids"]):
        raise ValueError("shadow forecast fixture IDs do not match the append-only shadow ledger")
    if set(partitions.shadow_settled_ids) != set(shadow_bundle["settled_fixture_ids"]):
        raise ValueError("settled shadow fixture IDs do not match the append-only shadow ledger")
    partitions.validate_sample_counts(holdout, shadow)
    partitions.validate_research_fixture_ids(evidence)

    research_evidence = {
        "market_id": market_id,
        "candidate_artifact_fingerprint": candidate_artifact_fingerprint,
        "candidate_ids": list(candidate_ids),
        "ranking": list(ranking),
        "evidence_fingerprint": cohort_fingerprint,
        "promotion_eligible": False,
    }
    result = assess_promotion_eligibility_with_partitions(
        candidate_id, research_evidence, holdout, shadow, policy, partitions,
    )
    result.update({
        "experiment_id": experiment_id,
        "research_artifact_id": artifact["artifact_id"],
        "research_artifact_fingerprint": artifact["evidence_fingerprint"],
        "candidate_artifact_fingerprint": candidate_artifact_fingerprint,
        "shadow_evidence_fingerprint": shadow.evidence_fingerprint,
        "shadow_forecast_dataset_fingerprint": shadow.forecast_dataset_fingerprint,
        "policy_version": policy.policy_version,
    })
    result.pop("assessment_fingerprint", None)
    result["assessment_fingerprint"] = _sha256_json(result)
    return result
