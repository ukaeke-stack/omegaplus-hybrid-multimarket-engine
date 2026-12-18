import pytest

from omegaplus_engine.learning.over25_temporal_benchmark_uncertainty import (
    evaluate_over25_temporal_benchmark_uncertainty,
)


def rows_and_assignments():
    rows = []
    assignments = {}
    for cluster_index in range(6):
        for fixture_index in range(20):
            fixture_id = f"fixture-{cluster_index}-{fixture_index}"
            rows.append({
                "fixture_id": fixture_id,
                "kickoff_at": (
                    f"2026-01-{cluster_index + 1:02d}T"
                    f"{fixture_index:02d}:00:00+00:00"
                ),
                "target_over_2_5": (cluster_index + fixture_index) % 2,
                "candidate_probability": 0.7 if (cluster_index + fixture_index) % 2 else 0.3,
                "benchmark_probability": 0.6 if (cluster_index + fixture_index) % 2 else 0.4,
            })
            assignments[fixture_id] = f"round-{cluster_index}"
    return rows, assignments


def evaluate(rows, assignments):
    return evaluate_over25_temporal_benchmark_uncertainty(
        rows, assignments, block_lengths=(2, 3, 4),
        replicates=300, random_seed=19,
    )


def test_temporal_benchmark_report_is_deterministic_and_diagnostic_only():
    rows, assignments = rows_and_assignments()
    first = evaluate(rows, assignments)
    assert first == evaluate(rows, assignments)
    assert first["sample_size"] == 120
    assert first["temporal_cluster_count"] == 6
    assert [item["block_length"] for item in first["block_length_sensitivity"]] == [2, 3, 4]
    assert first["negative_delta_favors_candidate"] is True
    assert first["status"] == "diagnostic_only"
    assert first["forecasting_authorized"] is False
    assert first["production_authorized"] is False


def test_rejects_missing_extra_or_duplicate_cluster_assignments():
    rows, assignments = rows_and_assignments()
    assignments.pop(rows[0]["fixture_id"])
    with pytest.raises(ValueError, match="every fixture"):
        evaluate(rows, assignments)
    rows, assignments = rows_and_assignments()
    assignments["unexpected-fixture"] = "round-0"
    with pytest.raises(ValueError, match="exactly cover"):
        evaluate(rows, assignments)
    rows, assignments = rows_and_assignments()
    rows[1]["fixture_id"] = rows[0]["fixture_id"]
    with pytest.raises(ValueError, match="duplicate fixture_id"):
        evaluate(rows, assignments)


def test_rejects_nonchronological_rows_and_overlapping_cluster_intervals():
    rows, assignments = rows_and_assignments()
    rows[1], rows[2] = rows[2], rows[1]
    with pytest.raises(ValueError, match="strictly chronological"):
        evaluate(rows, assignments)
    rows, assignments = rows_and_assignments()
    assignments["fixture-1-0"] = "round-0"
    with pytest.raises(ValueError, match="overlap or have ambiguous"):
        evaluate(rows, assignments)


def test_rejects_invalid_probability_and_single_class_sample():
    rows, assignments = rows_and_assignments()
    rows[0]["candidate_probability"] = 1.0
    with pytest.raises(ValueError, match="strictly between zero and one"):
        evaluate(rows, assignments)
    rows, assignments = rows_and_assignments()
    for row in rows:
        row["target_over_2_5"] = 1
    with pytest.raises(ValueError, match="both target classes"):
        evaluate(rows, assignments)


def test_rejects_invalid_block_lengths_and_small_samples():
    rows, assignments = rows_and_assignments()
    with pytest.raises(ValueError, match="at least two block lengths"):
        evaluate_over25_temporal_benchmark_uncertainty(
            rows, assignments, block_lengths=(2,), replicates=300,
        )
    with pytest.raises(ValueError, match="below minimum_sample_size"):
        evaluate_over25_temporal_benchmark_uncertainty(
            rows[:20], {key: assignments[key] for key in assignments if key in {
                row["fixture_id"] for row in rows[:20]
            }}, block_lengths=(2, 3), replicates=300,
        )
