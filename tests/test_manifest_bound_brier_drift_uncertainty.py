import pytest

from omegaplus_engine.learning.dataset_provenance import build_dataset_manifest
from omegaplus_engine.learning.manifest_bound_brier_drift_uncertainty import (
    evaluate_manifest_bound_over25_brier_drift_uncertainty,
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


def run(earlier, later, earlier_probability=0.5, later_probability=0.6, **kwargs):
    return evaluate_manifest_bound_over25_brier_drift_uncertainty(
        earlier, predictions(earlier, earlier_probability),
        later, predictions(later, later_probability),
        minimum_sample_size=100, bootstrap_replicates=1000, **kwargs,
    )


def test_reports_deterministic_brier_drift_interval():
    earlier = make_manifest("early", "2026-01-01T00:00:00Z",
                            "2026-02-01T00:00:00Z", "01-15")
    later = make_manifest("late", "2026-02-01T00:00:00Z",
                          "2026-03-01T00:00:00Z", "02-15")
    first = run(earlier, later)
    second = run(earlier, later)
    assert first == second
    assert first["bootstrap_interval"]["confidence_level"] == 0.95
    assert first["earlier_brier_score"] == pytest.approx(0.25)
    assert first["later_brier_score"] == pytest.approx(0.26)
    assert first["cross_fixture_dependence_accounted_for"] is False
    assert first["forecasting_authorized"] is False


def test_rejects_invalid_bootstrap_count():
    earlier = make_manifest("early", "2026-01-01T00:00:00Z",
                            "2026-02-01T00:00:00Z", "01-15")
    later = make_manifest("late", "2026-02-01T00:00:00Z",
                          "2026-03-01T00:00:00Z", "02-15")
    with pytest.raises(ValueError, match="at least 1000"):
        evaluate_manifest_bound_over25_brier_drift_uncertainty(
            earlier, predictions(earlier, 0.5),
            later, predictions(later, 0.6),
            bootstrap_replicates=999,
        )


def test_rejects_incomplete_predictions():
    earlier = make_manifest("early", "2026-01-01T00:00:00Z",
                            "2026-02-01T00:00:00Z", "01-15")
    later = make_manifest("late", "2026-02-01T00:00:00Z",
                          "2026-03-01T00:00:00Z", "02-15")
    with pytest.raises(ValueError, match="complete holdout"):
        evaluate_manifest_bound_over25_brier_drift_uncertainty(
            earlier, predictions(earlier, 0.5)[:-1],
            later, predictions(later, 0.6),
            bootstrap_replicates=1000,
        )
