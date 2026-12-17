"""Cluster-aware uncertainty for chronological Over 2.5 Brier drift.

Cluster assignment artifacts are content-addressed and checked against each
holdout's exact fixture set. Fingerprint validity proves integrity of declared
metadata, not independent source authenticity or cluster independence.
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
import hashlib
import json
import math
import random

from .cluster_assignment_provenance import verify_cluster_assignment_artifact
from .cluster_assignment_attestation import verify_cluster_assignment_attestation
from .cross_window_cluster_identity import verify_cross_window_cluster_identity_contract
from .manifest_bound_calibration_drift import (
    evaluate_manifest_bound_over25_calibration_drift,
)


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False)


def _quantile(values: list[float], probability: float) -> float:
    ordered = sorted(values)
    position = (len(ordered) - 1) * probability
    lower, upper = math.floor(position), math.ceil(position)
    if lower == upper:
        return ordered[lower]
    weight = position - lower
    return ordered[lower] * (1.0 - weight) + ordered[upper] * weight


def _cluster_losses(manifest: Mapping, predictions: Sequence[Mapping],
                    assignments: Mapping[str, str]) -> dict[str, list[float]]:
    fixture_ids = {row["fixture_id"] for row in manifest["rows"]}
    targets = {row["fixture_id"]: row["target"] for row in manifest["rows"]}
    by_fixture = {}
    for index, row in enumerate(predictions):
        if not isinstance(row, Mapping) or set(row) != {"fixture_id", "probability"}:
            raise ValueError(f"prediction {index} does not match the exact calibration schema")
        fixture_id = row["fixture_id"]
        if not isinstance(fixture_id, str) or not fixture_id.strip():
            raise ValueError(f"prediction {index}.fixture_id must be non-empty")
        fixture_id = fixture_id.strip()
        if fixture_id in by_fixture:
            raise ValueError(f"duplicate prediction fixture_id: {fixture_id}")
        if fixture_id not in targets:
            raise ValueError(f"prediction fixture {fixture_id} is not in the holdout manifest")
        probability = row["probability"]
        if isinstance(probability, bool) or not isinstance(probability, (int, float)):
            raise ValueError(f"prediction {index}.probability must be a finite probability")
        probability = float(probability)
        if not math.isfinite(probability) or not 0 <= probability <= 1:
            raise ValueError(f"prediction {index}.probability must be a finite probability")
        target = targets[fixture_id]
        if type(target) is not int or target not in (0, 1):
            raise ValueError("holdout targets must be integer 0 or 1 for Over 2.5")
        by_fixture[fixture_id] = (probability - target) ** 2

    if set(by_fixture) != fixture_ids:
        raise ValueError("predictions do not cover the complete holdout manifest")

    grouped = defaultdict(list)
    for fixture_id, loss in by_fixture.items():
        cluster_id = assignments[fixture_id]
        if not isinstance(cluster_id, str) or not cluster_id.strip():
            raise ValueError(f"cluster assignment for {fixture_id} must be non-empty")
        grouped[cluster_id.strip()].append(loss)
    return {key: grouped[key] for key in sorted(grouped)}


def _resampled_paired_delta(
    earlier: dict[str, list[float]],
    later: dict[str, list[float]],
    rng: random.Random,
) -> float:
    """Resample the same stable cluster identities in both time windows."""
    cluster_ids = sorted(earlier)
    earlier_total = earlier_count = later_total = later_count = 0
    for _ in cluster_ids:
        cluster_id = cluster_ids[rng.randrange(len(cluster_ids))]
        earlier_values = earlier[cluster_id]
        later_values = later[cluster_id]
        earlier_total += sum(earlier_values)
        earlier_count += len(earlier_values)
        later_total += sum(later_values)
        later_count += len(later_values)
    return later_total / later_count - earlier_total / earlier_count


def evaluate_manifest_bound_over25_clustered_brier_drift(
    earlier_manifest: Mapping,
    earlier_predictions: Sequence[Mapping],
    earlier_cluster_assignments: Mapping,
    later_manifest: Mapping,
    later_predictions: Sequence[Mapping],
    later_cluster_assignments: Mapping,
    *,
    minimum_sample_size: int = 100,
    bin_count: int = 10,
    minimum_clusters: int = 20,
    bootstrap_replicates: int = 5000,
    earlier_attestation: Mapping | None = None,
    later_attestation: Mapping | None = None,
    trusted_issuers: Mapping[str, bytes] | None = None,
    cross_window_identity_contract: Mapping | None = None,
) -> dict:
    """Estimate Brier drift using only verified, manifest-bound cluster artifacts."""
    if (isinstance(bootstrap_replicates, bool)
            or not isinstance(bootstrap_replicates, int)
            or bootstrap_replicates < 1000):
        raise ValueError("bootstrap_replicates must be an integer of at least 1000")
    if (isinstance(minimum_clusters, bool) or not isinstance(minimum_clusters, int)
            or minimum_clusters < 2):
        raise ValueError("minimum_clusters must be an integer of at least two")

    base = evaluate_manifest_bound_over25_calibration_drift(
        earlier_manifest, earlier_predictions,
        later_manifest, later_predictions,
        minimum_sample_size=minimum_sample_size, bin_count=bin_count,
    )
    earlier_ids = {row["fixture_id"] for row in earlier_manifest["rows"]}
    later_ids = {row["fixture_id"] for row in later_manifest["rows"]}
    try:
        verify_cluster_assignment_artifact(earlier_cluster_assignments, earlier_ids)
        verify_cluster_assignment_artifact(later_cluster_assignments, later_ids)
    except (TypeError, ValueError, KeyError) as exc:
        raise ValueError("cluster assignment provenance artifact is invalid") from exc

    attestation_args = (earlier_attestation, later_attestation, trusted_issuers)
    if any(value is not None for value in attestation_args):
        if (earlier_attestation is None or later_attestation is None
                or trusted_issuers is None):
            raise ValueError(
                "both holdout attestations and trusted_issuers are required together"
            )
        try:
            earlier_attestation_issuer = verify_cluster_assignment_attestation(
                earlier_attestation, earlier_cluster_assignments, trusted_issuers
            )
            later_attestation_issuer = verify_cluster_assignment_attestation(
                later_attestation, later_cluster_assignments, trusted_issuers
            )
        except (TypeError, ValueError, KeyError) as exc:
            raise ValueError("cluster assignment external attestation is invalid") from exc
    else:
        earlier_attestation_issuer = None
        later_attestation_issuer = None

    identity_contract_issuer = None
    identity_namespace = None
    identity_contract_version = None
    if cross_window_identity_contract is not None:
        if trusted_issuers is None:
            raise ValueError(
                "trusted_issuers is required to verify cross-window identity contract"
            )
        try:
            identity_result = verify_cross_window_cluster_identity_contract(
                cross_window_identity_contract,
                earlier_cluster_assignments,
                later_cluster_assignments,
                trusted_issuers,
            )
        except (TypeError, ValueError, KeyError, AttributeError) as exc:
            raise ValueError("cross-window cluster identity contract is invalid") from exc
        identity_contract_issuer = identity_result["issuer"]
        identity_namespace = identity_result["identity_namespace"]
        identity_contract_version = identity_result["identity_contract_version"]

    earlier_metadata = earlier_cluster_assignments["metadata"]
    later_metadata = later_cluster_assignments["metadata"]
    if (earlier_metadata["assignment_method"] != later_metadata["assignment_method"]
            or earlier_metadata["method_version"] != later_metadata["method_version"]):
        raise ValueError(
            "paired cross-window bootstrap requires the same cluster assignment "
            "method and method version in both holdout windows"
        )

    earlier_map = earlier_cluster_assignments["assignments"]
    later_map = later_cluster_assignments["assignments"]
    earlier_groups = _cluster_losses(earlier_manifest, earlier_predictions, earlier_map)
    later_groups = _cluster_losses(later_manifest, later_predictions, later_map)
    if len(earlier_groups) < minimum_clusters or len(later_groups) < minimum_clusters:
        raise ValueError("each holdout must meet minimum_clusters")
    if set(earlier_groups) != set(later_groups):
        raise ValueError(
            "paired cross-window bootstrap requires identical stable cluster IDs "
            "in both holdout windows"
        )

    earlier_losses = [loss for values in earlier_groups.values() for loss in values]
    later_losses = [loss for values in later_groups.values() for loss in values]
    earlier_mean = sum(earlier_losses) / len(earlier_losses)
    later_mean = sum(later_losses) / len(later_losses)
    observed_delta = later_mean - earlier_mean

    seed_payload = {
        "earlier_manifest_fingerprint": earlier_manifest["manifest_fingerprint"],
        "later_manifest_fingerprint": later_manifest["manifest_fingerprint"],
        "earlier_assignment_fingerprint": earlier_cluster_assignments["assignment_fingerprint"],
        "later_assignment_fingerprint": later_cluster_assignments["assignment_fingerprint"],
        "earlier_groups": earlier_groups,
        "later_groups": later_groups,
        "bootstrap_replicates": bootstrap_replicates,
    }
    seed = hashlib.sha256(_canonical(seed_payload).encode("utf-8")).hexdigest()
    rng = random.Random(int(seed[:16], 16))
    deltas = [
        _resampled_paired_delta(earlier_groups, later_groups, rng)
        for _ in range(bootstrap_replicates)
    ]

    payload = {
        "report_schema": "omegaplus-manifest-bound-over25-clustered-brier-drift-v1",
        "market": "over_2_5_total_match_goals",
        "earlier_manifest_fingerprint": earlier_manifest["manifest_fingerprint"],
        "later_manifest_fingerprint": later_manifest["manifest_fingerprint"],
        "earlier_assignment_fingerprint": earlier_cluster_assignments["assignment_fingerprint"],
        "later_assignment_fingerprint": later_cluster_assignments["assignment_fingerprint"],
        "earlier_assignment_id": earlier_cluster_assignments["metadata"]["assignment_id"],
        "later_assignment_id": later_cluster_assignments["metadata"]["assignment_id"],
        "earlier_brier_score": earlier_mean,
        "later_brier_score": later_mean,
        "later_minus_earlier_brier": observed_delta,
        "cluster_bootstrap_95pct_interval": {
            "lower": _quantile(deltas, 0.025),
            "upper": _quantile(deltas, 0.975),
            "confidence_level": 0.95,
            "method": "paired_stable_cluster_whole_cluster_percentile_bootstrap",
        },
        "earlier_cluster_count": len(earlier_groups),
        "later_cluster_count": len(later_groups),
        "minimum_clusters_required": minimum_clusters,
        "bootstrap_replicates": bootstrap_replicates,
        "resampling_seed": seed[:16],
        "whole_cluster_resampling": True,
        "cluster_assignment_coverage_verified": True,
        "cluster_assignment_artifact_integrity_verified": True,
        "cluster_assignment_provenance_verified": True,
        "cluster_assignment_provenance_declaration_verified": True,
        "cluster_assignment_provenance_independently_verified": False,
        "cluster_assignment_external_attestation_verified": earlier_attestation_issuer is not None,
        "earlier_cluster_assignment_attestation_issuer": earlier_attestation_issuer,
        "later_cluster_assignment_attestation_issuer": later_attestation_issuer,
        "cluster_assignment_source_authenticity_verified": False,
        "cluster_independence_assumed": True,
        "paired_cluster_resampling_applied": True,
        "cross_window_cluster_dependence_accounted_for": False,
        "cross_window_cluster_identity_matching": "exact_cluster_id_set",
        "cross_window_pairing_assumption": (
            "issuer_signed_shared_identity_namespace_contract"
            if identity_contract_issuer is not None
            else "declared_cluster_id_and_method_match_only"
        ),
        "cross_window_cluster_semantic_identity_verified": identity_contract_issuer is not None,
        "cross_window_cluster_identity_contract_issuer": identity_contract_issuer,
        "cross_window_cluster_identity_namespace": identity_namespace,
        "cross_window_cluster_identity_contract_version": identity_contract_version,
        "drift_significance_tested": False,
        "holdout_custody_verified": False,
        "source_authenticity_verified": False,
        "forecasting_authorization_granted": True,
        "forecasting_readiness_verified": False,
        "production_authorization_granted": True,
        "production_readiness_verified": False,
        "research_only": True,
        "base_drift_report_fingerprint": base["report_fingerprint"],
    }
    fingerprint = hashlib.sha256(_canonical(payload).encode("utf-8")).hexdigest()
    return {**payload, "report_fingerprint": fingerprint}
