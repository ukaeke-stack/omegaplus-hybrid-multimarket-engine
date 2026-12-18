import random

import pytest

from omegaplus_engine.learning.temporal_cluster_bootstrap import (
    ordered_temporal_cluster_ids,
    resample_paired_temporal_cluster_deltas,
    verify_matching_temporal_cluster_order,
)


def manifest_and_assignments():
    rows = []
    assignments = {}
    for cluster_index in range(5):
        for fixture_index in range(2):
            fixture_id = f"fixture-{cluster_index}-{fixture_index}"
            rows.append({
                "fixture_id": fixture_id,
                "kickoff_at_utc": f"2026-01-{cluster_index * 2 + 1:02d}T12:00:00Z",
            })
            assignments[fixture_id] = f"round-{cluster_index}"
    return {"rows": rows}, assignments


def test_orders_clusters_by_manifest_kickoff_not_identifier():
    manifest, assignments = manifest_and_assignments()
    assert ordered_temporal_cluster_ids(manifest, assignments) == [
        "round-0", "round-1", "round-2", "round-3", "round-4"
    ]


def test_rejects_overlapping_cluster_time_intervals():
    manifest, assignments = manifest_and_assignments()
    manifest["rows"][-1]["kickoff_at_utc"] = "2026-01-07T12:00:00Z"
    with pytest.raises(ValueError, match="overlap or have ambiguous"):
        ordered_temporal_cluster_ids(manifest, assignments)


def test_rejects_incomplete_assignment_coverage():
    manifest, assignments = manifest_and_assignments()
    assignments.pop(next(iter(assignments)))
    with pytest.raises(ValueError, match="exactly cover"):
        ordered_temporal_cluster_ids(manifest, assignments)


def test_paired_circular_block_bootstrap_is_deterministic():
    ids = [f"round-{i}" for i in range(8)]
    earlier = {key: [0.2, 0.4] for key in ids}
    later = {key: [0.3, 0.5] for key in ids}
    first, block_count = resample_paired_temporal_cluster_deltas(
        earlier, later, ids, block_length=3, replicates=500,
        rng=random.Random(17),
    )
    second, _ = resample_paired_temporal_cluster_deltas(
        earlier, later, ids, block_length=3, replicates=500,
        rng=random.Random(17),
    )
    assert first == second
    assert len(first) == 500
    assert block_count == 3


@pytest.mark.parametrize("block_length", [True, 0, 1, 9, 2.5])
def test_rejects_invalid_block_length(block_length):
    ids = [f"round-{i}" for i in range(8)]
    groups = {key: [0.2] for key in ids}
    with pytest.raises(ValueError, match="block_length"):
        resample_paired_temporal_cluster_deltas(
            groups, groups, ids, block_length=block_length, replicates=10,
            rng=random.Random(1),
        )


def test_rejects_different_ordered_cluster_identity_sets():
    ids = [f"round-{i}" for i in range(8)]
    groups = {key: [0.2] for key in ids}
    with pytest.raises(ValueError, match="exact ordered cluster IDs"):
        resample_paired_temporal_cluster_deltas(
            groups, groups, list(reversed(ids)), block_length=2,
            replicates=10, rng=random.Random(1),
        )


def test_rejects_nonfinite_cluster_losses():
    ids = [f"round-{i}" for i in range(8)]
    earlier = {key: [0.2] for key in ids}
    later = dict(earlier)
    later[ids[0]] = [float("nan")]
    with pytest.raises(ValueError, match="finite numeric"):
        resample_paired_temporal_cluster_deltas(
            earlier, later, ids, block_length=2, replicates=10,
            rng=random.Random(1),
        )



def test_requires_same_chronological_cluster_order_in_both_windows():
    earlier, earlier_assignments = manifest_and_assignments()
    later, later_assignments = manifest_and_assignments()
    assert verify_matching_temporal_cluster_order(
        earlier, earlier_assignments, later, later_assignments
    ) == [f"round-{i}" for i in range(5)]
    later["rows"].reverse()
    assert verify_matching_temporal_cluster_order(
        earlier, earlier_assignments, later, later_assignments
    ) == [f"round-{i}" for i in range(5)]


def test_rejects_changed_temporal_cluster_identity_sequence():
    earlier, earlier_assignments = manifest_and_assignments()
    later, later_assignments = manifest_and_assignments()
    later_assignments = {
        fixture_id: ("changed-" + cluster_id if cluster_id == "round-2" else cluster_id)
        for fixture_id, cluster_id in later_assignments.items()
    }
    with pytest.raises(ValueError, match="different chronological cluster identity order"):
        verify_matching_temporal_cluster_order(
            earlier, earlier_assignments, later, later_assignments
        )
