import copy

import pytest

from omegaplus_engine.learning.cluster_assignment_provenance import (
    build_cluster_assignment_artifact,
    verify_cluster_assignment_artifact,
)


def metadata():
    return {
        "assignment_id": "league-rounds-2026-v1",
        "assignment_method": "competition-and-matchweek grouping",
        "method_version": "1.0.0",
        "source_reference": "https://example.invalid/competition-calendar",
        "access_basis": "public synthetic test fixture metadata",
        "created_at_utc": "2026-03-01T12:00:00Z",
    }


def test_artifact_is_deterministic_and_verifies_exact_fixture_coverage():
    assignments = {"fixture-b": "round-2", "fixture-a": "round-1"}
    first = build_cluster_assignment_artifact(metadata(), assignments)
    second = build_cluster_assignment_artifact(metadata(), dict(reversed(list(assignments.items()))))
    assert first == second
    assert verify_cluster_assignment_artifact(first, {"fixture-a", "fixture-b"}) is True


def test_rejects_fingerprint_tampering():
    artifact = build_cluster_assignment_artifact(metadata(), {"fixture-a": "round-1"})
    tampered = copy.deepcopy(artifact)
    tampered["assignments"]["fixture-a"] = "round-9"
    with pytest.raises(ValueError, match="fingerprint mismatch"):
        verify_cluster_assignment_artifact(tampered)


def test_rejects_fixture_coverage_mismatch():
    artifact = build_cluster_assignment_artifact(metadata(), {"fixture-a": "round-1"})
    with pytest.raises(ValueError, match="exactly the expected fixture IDs"):
        verify_cluster_assignment_artifact(artifact, {"fixture-a", "fixture-b"})


def test_rejects_naive_creation_timestamp():
    invalid = metadata()
    invalid["created_at_utc"] = "2026-03-01T12:00:00"
    with pytest.raises(ValueError, match="timezone-aware"):
        build_cluster_assignment_artifact(invalid, {"fixture-a": "round-1"})


def test_rejects_empty_cluster_identifier():
    with pytest.raises(ValueError, match="non-empty"):
        build_cluster_assignment_artifact(metadata(), {"fixture-a": "  "})
