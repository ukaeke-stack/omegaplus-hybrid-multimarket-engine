import pytest

from omegaplus_engine.learning.dataset_provenance import build_dataset_manifest
from omegaplus_engine.learning.manifest_bound_calibration_drift import (
    evaluate_manifest_bound_over25_calibration_drift,
)


def make_manifest(dataset_id, start, end, day):
    metadata = {
        "dataset_id": dataset_id,
        "dataset_role": "holdout",
        "source_name": "synthetic-test-provider",
        "source_reference": "https://example.invalid/results",
        "access_basis": "synthetic test data",
        "label_schema": "over_2_5_total_match_goals_binary_v1",
        "window_start_utc": start,
        "window_end_utc": end,
        "settlement_cutoff_utc": end.replace("T00:00:00Z", "T01:00:00Z"),
        "created_at_utc": end.replace("T00:00:00Z", "T02:00:00Z"),
    }
    rows = [{
        "fixture_id": f"{dataset_id}-{i:03d}",
        "kickoff_at_utc": f"2026-{day}T12:00:00Z",
        "settled_at_utc": f"2026-{day}T14:00:00Z",
        "target": i % 2,
        "source_reference": "https://example.invalid/match",
    } for i in range(120)]
    return build_dataset_manifest(metadata, rows)


def predictions(manifest, probability=0.5):
    return [{
        "fixture_id": row["fixture_id"],
        "probability": probability,
    } for row in manifest["rows"]]


def evaluate(earlier, later, first=None, second=None):
    return evaluate_manifest_bound_over25_calibration_drift(
        earlier, first or predictions(earlier),
        later, second or predictions(later),
        minimum_sample_size=100, bin_count=10,
    )


def test_reports_manifest_bound_chronological_calibration_deltas():
    earlier = make_manifest(
        "early", "2026-01-01T00:00:00Z", "2026-02-01T00:00:00Z", "01-15"
    )
    later = make_manifest(
        "late", "2026-02-01T00:00:00Z", "2026-03-01T00:00:00Z", "02-15"
    )
    report = evaluate(earlier, later)
    assert report["chronological_non_overlapping_windows_verified"] is True
    assert report["fixture_id_disjointness_verified"] is True
    assert report["earlier_window"]["manifest_fingerprint"] == earlier["manifest_fingerprint"]
    assert report["later_window"]["manifest_fingerprint"] == later["manifest_fingerprint"]
    assert report["drift_significance_tested"] is False
    assert report["forecasting_authorized"] is False


def test_rejects_overlapping_or_reversed_windows():
    earlier = make_manifest(
        "early", "2026-01-01T00:00:00Z", "2026-02-01T00:00:00Z", "01-15"
    )
    overlapping = make_manifest(
        "overlap", "2026-01-15T00:00:00Z", "2026-03-01T00:00:00Z", "02-15"
    )
    with pytest.raises(ValueError, match="chronological and non-overlapping"):
        evaluate(earlier, overlapping)

    reversed_early = make_manifest(
        "later-first", "2026-03-01T00:00:00Z", "2026-04-01T00:00:00Z", "03-15"
    )
    reversed_late = make_manifest(
        "earlier-second", "2026-01-01T00:00:00Z", "2026-02-01T00:00:00Z", "01-15"
    )
    with pytest.raises(ValueError, match="chronological and non-overlapping"):
        evaluate(reversed_early, reversed_late)


def test_rejects_fixture_overlap_even_with_disjoint_time_metadata():
    earlier = make_manifest(
        "early", "2026-01-01T00:00:00Z", "2026-02-01T00:00:00Z", "01-15"
    )
    later = make_manifest(
        "late", "2026-02-01T00:00:00Z", "2026-03-01T00:00:00Z", "02-15"
    )
    rows = [dict(row) for row in later["rows"]]
    rows[0]["fixture_id"] = earlier["rows"][0]["fixture_id"]
    # Rebuild to create a valid later manifest with a reused fixture ID.
    rebuilt = build_dataset_manifest(dict(later["metadata"]), rows)
    with pytest.raises(ValueError, match="must not share fixture IDs"):
        evaluate(earlier, rebuilt)


def test_rejects_missing_or_extra_predictions():
    earlier = make_manifest(
        "early", "2026-01-01T00:00:00Z", "2026-02-01T00:00:00Z", "01-15"
    )
    later = make_manifest(
        "late", "2026-02-01T00:00:00Z", "2026-03-01T00:00:00Z", "02-15"
    )
    with pytest.raises(ValueError, match="complete holdout"):
        evaluate(earlier, later, predictions(earlier)[:-1], predictions(later))
    extra = predictions(earlier) + [{
        "fixture_id": "not-in-manifest", "probability": 0.5
    }]
    with pytest.raises(ValueError, match="not in the holdout"):
        evaluate(earlier, later, extra, predictions(later))
