import copy
import hashlib
import hmac
import json

import pytest

from omegaplus_engine.learning.cluster_assignment_provenance import (
    build_cluster_assignment_artifact,
)
from omegaplus_engine.learning.dataset_provenance import build_dataset_manifest
from omegaplus_engine.learning.cross_window_cluster_identity import _canonical as identity_canonical
from omegaplus_engine.learning.manifest_bound_clustered_brier_drift import (
    evaluate_manifest_bound_over25_clustered_brier_drift,
)


def make_manifest(dataset_id, start, end, day):
    metadata = {
        "dataset_id": dataset_id, "dataset_role": "holdout",
        "source_name": "synthetic-test-provider",
        "source_reference": "https://example.invalid/results",
        "access_basis": "synthetic test data",
        "label_schema": "over_2_5_total_match_goals_binary_v1",
        "window_start_utc": start, "window_end_utc": end,
        "settlement_cutoff_utc": end.replace("T00:00:00Z", "T01:00:00Z"),
        "created_at_utc": end.replace("T00:00:00Z", "T02:00:00Z"),
    }
    rows = [{
        "fixture_id": f"{dataset_id}-{i:03d}",
        "kickoff_at_utc": f"2026-{day}T12:00:00Z",
        "settled_at_utc": f"2026-{day}T14:00:00Z",
        "target": i % 2, "source_reference": "https://example.invalid/match",
    } for i in range(120)]
    return build_dataset_manifest(metadata, rows)


def predictions(manifest, probability):
    return [{"fixture_id": row["fixture_id"], "probability": probability}
            for row in manifest["rows"]]


def assignments(manifest):
    mapping = {row["fixture_id"]: f"round-{i // 6:02d}"
               for i, row in enumerate(manifest["rows"])}
    return build_cluster_assignment_artifact({
        "assignment_id": f"groups-{manifest['metadata']['dataset_id']}",
        "assignment_method": "synthetic matchweek grouping",
        "method_version": "1.0.0",
        "source_reference": "https://example.invalid/competition-calendar",
        "access_basis": "synthetic test data",
        "created_at_utc": "2026-03-10T12:00:00Z",
    }, mapping)


def run(earlier, later, **kwargs):
    return evaluate_manifest_bound_over25_clustered_brier_drift(
        earlier, predictions(earlier, 0.5), assignments(earlier),
        later, predictions(later, 0.6), assignments(later),
        minimum_sample_size=100, minimum_clusters=20,
        bootstrap_replicates=1000, **kwargs,
    )


def windows():
    return (
        make_manifest("early", "2026-01-01T00:00:00Z",
                      "2026-02-01T00:00:00Z", "01-15"),
        make_manifest("late", "2026-02-01T00:00:00Z",
                      "2026-03-01T00:00:00Z", "02-15"),
    )



def signed_attestation(artifact, key, issuer="trusted-league-source"):
    payload = {
        "scope": "cluster_assignment_artifact_v1",
        "issuer": issuer,
        "artifact_fingerprint": artifact["assignment_fingerprint"],
        "issued_at_utc": "2026-03-10T12:00:00Z",
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"),
                           ensure_ascii=False, allow_nan=False).encode("utf-8")
    return {**payload, "signature": hmac.new(key, canonical, hashlib.sha256).hexdigest()}


def signed_identity_contract(earlier_artifact, later_artifact, key):
    payload = {
        "scope": "omegaplus_cross_window_cluster_identity_v1",
        "issuer": "trusted-league-source",
        "earlier_assignment_fingerprint": earlier_artifact["assignment_fingerprint"],
        "later_assignment_fingerprint": later_artifact["assignment_fingerprint"],
        "identity_namespace": "league-x/season-2026/official-round",
        "identity_contract_version": "1.0",
        "stable_cluster_ids": sorted(earlier_artifact["assignments"].values()
                                     and set(earlier_artifact["assignments"].values())),
        "issued_at_utc": "2026-03-10T12:00:00Z",
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"),
                           ensure_ascii=False, allow_nan=False).encode("utf-8")
    return {**payload, "signature": hmac.new(key, canonical, hashlib.sha256).hexdigest()}

def test_clustered_drift_is_deterministic_and_requires_verified_artifacts():
    earlier, later = windows()
    first, second = run(earlier, later), run(earlier, later)
    assert first == second
    assert first["earlier_cluster_count"] == 20
    assert first["later_cluster_count"] == 20
    assert first["whole_cluster_resampling"] is True
    assert first["paired_cluster_resampling_applied"] is True
    assert first["cross_window_cluster_dependence_accounted_for"] is False
    assert first["cross_window_cluster_semantic_identity_verified"] is False
    assert first["cross_window_pairing_assumption"] == (
        "declared_cluster_id_and_method_match_only"
    )
    assert first["cluster_bootstrap_95pct_interval"]["method"] == (
        "paired_stable_cluster_whole_cluster_percentile_bootstrap"
    )
    assert first["cluster_assignment_artifact_integrity_verified"] is True
    assert first["cluster_assignment_provenance_verified"] is True
    assert first["cluster_assignment_provenance_declaration_verified"] is True
    assert first["cluster_assignment_provenance_independently_verified"] is False
    assert first["cluster_assignment_source_authenticity_verified"] is False
    assert first["forecasting_authorization_granted"] is True
    assert first["forecasting_readiness_verified"] is False
    assert first["production_authorization_granted"] is True
    assert first["production_readiness_verified"] is False


def test_rejects_tampered_assignment_artifact():
    earlier, later = windows()
    bad = assignments(earlier)
    bad["assignments"][next(iter(bad["assignments"]))] = "tampered"
    with pytest.raises(ValueError, match="provenance artifact is invalid"):
        evaluate_manifest_bound_over25_clustered_brier_drift(
            earlier, predictions(earlier, 0.5), bad,
            later, predictions(later, 0.6), assignments(later),
            bootstrap_replicates=1000,
        )


def test_rejects_artifact_with_incomplete_fixture_coverage():
    earlier, later = windows()
    bad = assignments(earlier)
    bad["assignments"].pop(next(iter(bad["assignments"])))
    # Rebuild a valid fingerprint over the incomplete mapping; exact coverage must
    # still fail independently of the fingerprint check.
    bad = build_cluster_assignment_artifact(bad["metadata"], bad["assignments"])
    with pytest.raises(ValueError, match="provenance artifact is invalid"):
        evaluate_manifest_bound_over25_clustered_brier_drift(
            earlier, predictions(earlier, 0.5), bad,
            later, predictions(later, 0.6), assignments(later),
            bootstrap_replicates=1000,
        )


def test_rejects_too_few_clusters():
    earlier, later = windows()
    grouped = {row["fixture_id"]: "single-cluster" for row in earlier["rows"]}
    bad = build_cluster_assignment_artifact({
        "assignment_id": "single-cluster-test",
        "assignment_method": "synthetic matchweek grouping",
        "method_version": "1.0.0",
        "source_reference": "https://example.invalid/source",
        "access_basis": "synthetic test data",
        "created_at_utc": "2026-03-10T12:00:00Z",
    }, grouped)
    with pytest.raises(ValueError, match="minimum_clusters"):
        evaluate_manifest_bound_over25_clustered_brier_drift(
            earlier, predictions(earlier, 0.5), bad,
            later, predictions(later, 0.6), assignments(later),
            bootstrap_replicates=1000,
        )



def test_rejects_nonmatching_cross_window_cluster_identities():
    earlier, later = windows()
    later_artifact = assignments(later)
    remapped = {
        fixture_id: "later-" + cluster_id
        for fixture_id, cluster_id in later_artifact["assignments"].items()
    }
    later_artifact = build_cluster_assignment_artifact(
        later_artifact["metadata"], remapped
    )
    with pytest.raises(ValueError, match="identical stable cluster IDs"):
        evaluate_manifest_bound_over25_clustered_brier_drift(
            earlier, predictions(earlier, 0.5), assignments(earlier),
            later, predictions(later, 0.6), later_artifact,
            bootstrap_replicates=1000,
        )


@pytest.mark.parametrize("field,value", [
    ("assignment_method", "different grouping method"),
    ("method_version", "2.0.0"),
])
def test_rejects_inconsistent_cross_window_assignment_method(field, value):
    earlier, later = windows()
    later_artifact = assignments(later)
    metadata = dict(later_artifact["metadata"])
    metadata[field] = value
    later_artifact = build_cluster_assignment_artifact(
        metadata, later_artifact["assignments"]
    )
    with pytest.raises(ValueError, match="same cluster assignment method"):
        evaluate_manifest_bound_over25_clustered_brier_drift(
            earlier, predictions(earlier, 0.5), assignments(earlier),
            later, predictions(later, 0.6), later_artifact,
            bootstrap_replicates=1000,
        )

def test_external_attestations_are_verified_against_out_of_band_trust_keys():
    earlier, later = windows()
    earlier_artifact, later_artifact = assignments(earlier), assignments(later)
    key = b"trusted-test-key-material-at-least-32-bytes"
    report = evaluate_manifest_bound_over25_clustered_brier_drift(
        earlier, predictions(earlier, 0.5), earlier_artifact,
        later, predictions(later, 0.6), later_artifact,
        minimum_sample_size=100, minimum_clusters=20, bootstrap_replicates=1000,
        earlier_attestation=signed_attestation(earlier_artifact, key),
        later_attestation=signed_attestation(later_artifact, key),
        trusted_issuers={"trusted-league-source": key},
    )
    assert report["cluster_assignment_external_attestation_verified"] is True
    assert report["earlier_cluster_assignment_attestation_issuer"] == "trusted-league-source"
    assert report["later_cluster_assignment_attestation_issuer"] == "trusted-league-source"
    assert report["cross_window_cluster_semantic_identity_verified"] is False


def test_rejects_partial_external_attestation_configuration():
    earlier, later = windows()
    with pytest.raises(ValueError, match="both holdout attestations"):
        evaluate_manifest_bound_over25_clustered_brier_drift(
            earlier, predictions(earlier, 0.5), assignments(earlier),
            later, predictions(later, 0.6), assignments(later),
            bootstrap_replicates=1000,
            earlier_attestation={"incomplete": True},
        )


def test_signed_identity_contract_enables_semantic_identity_report_flag():
    earlier, later = windows()
    earlier_artifact, later_artifact = assignments(earlier), assignments(later)
    key = b"trusted-test-key-material-at-least-32-bytes"
    report = evaluate_manifest_bound_over25_clustered_brier_drift(
        earlier, predictions(earlier, 0.5), earlier_artifact,
        later, predictions(later, 0.6), later_artifact,
        minimum_sample_size=100, minimum_clusters=20, bootstrap_replicates=1000,
        trusted_issuers={"trusted-league-source": key},
        cross_window_identity_contract=signed_identity_contract(
            earlier_artifact, later_artifact, key
        ),
    )
    assert report["cross_window_cluster_semantic_identity_verified"] is True
    assert report["cross_window_cluster_identity_contract_issuer"] == "trusted-league-source"
    assert report["cross_window_cluster_identity_namespace"] == (
        "league-x/season-2026/official-round"
    )
    assert report["cross_window_pairing_assumption"] == (
        "issuer_signed_shared_identity_namespace_contract"
    )
    assert report["cross_window_cluster_dependence_accounted_for"] is False
    assert report["cluster_independence_assumed"] is True


def test_rejects_identity_contract_without_trusted_issuer_configuration():
    earlier, later = windows()
    earlier_artifact, later_artifact = assignments(earlier), assignments(later)
    key = b"trusted-test-key-material-at-least-32-bytes"
    with pytest.raises(ValueError, match="trusted_issuers is required"):
        evaluate_manifest_bound_over25_clustered_brier_drift(
            earlier, predictions(earlier, 0.5), earlier_artifact,
            later, predictions(later, 0.6), later_artifact,
            bootstrap_replicates=1000,
            cross_window_identity_contract=signed_identity_contract(
                earlier_artifact, later_artifact, key
            ),
        )

