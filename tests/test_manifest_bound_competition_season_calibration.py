import pytest

from omegaplus_engine.learning.dataset_provenance import build_dataset_manifest
from omegaplus_engine.learning.manifest_bound_competition_season_calibration import (
    evaluate_manifest_bound_over25_competition_season_calibration,
)


def make_manifest():
    metadata = {
        "dataset_id": "competition-season-holdout",
        "dataset_role": "holdout",
        "source_name": "synthetic-test-provider",
        "source_reference": "https://example.invalid/results",
        "access_basis": "synthetic test data",
        "label_schema": "over_2_5_total_match_goals_binary_v1",
        "window_start_utc": "2026-01-01T00:00:00Z",
        "window_end_utc": "2026-04-01T00:00:00Z",
        "settlement_cutoff_utc": "2026-04-01T01:00:00Z",
        "created_at_utc": "2026-04-01T02:00:00Z",
    }
    rows = [{
        "fixture_id": f"fixture-{i:03d}",
        "kickoff_at_utc": f"2026-{1 + i // 80:02d}-15T12:00:00Z",
        "settled_at_utc": f"2026-{1 + i // 80:02d}-15T14:00:00Z",
        "target": i % 2,
        "source_reference": "https://example.invalid/match",
    } for i in range(160)]
    return build_dataset_manifest(metadata, rows)


def inputs(manifest):
    predictions = []
    assignments = {}
    for i, row in enumerate(manifest["rows"]):
        predictions.append({"fixture_id": row["fixture_id"], "probability": 0.4 + (i % 3) * 0.1})
        assignments[row["fixture_id"]] = "league-a-2025" if i < 80 else "league-b-2025"
    return predictions, assignments


def evaluate(manifest, predictions=None, assignments=None, **kwargs):
    default_predictions, default_assignments = inputs(manifest)
    return evaluate_manifest_bound_over25_competition_season_calibration(
        manifest,
        default_predictions if predictions is None else predictions,
        default_assignments if assignments is None else assignments,
        minimum_group_size=30,
        **kwargs,
    )


def test_reports_competition_season_calibration_and_uncertainty():
    manifest = make_manifest()
    report = evaluate(manifest)
    assert report["competition_season_count"] == 2
    assert all(group["status"] == "evaluated" for group in report["groups"])
    assert all("brier_score" in group["metrics"] for group in report["groups"])
    assert all(group["metrics"]["uncertainty_method"] == "wilson_95pct_per_reliability_bin"
               for group in report["groups"])
    assert report["forecasting_authorized"] is False
    assert report["champion_selection_authorized_by_this_report"] is False


def test_keeps_small_groups_visible_as_not_evaluable():
    manifest = make_manifest()
    predictions, assignments = inputs(manifest)
    for fixture_id in list(assignments)[:70]:
        assignments[fixture_id] = "small-group"
    report = evaluate(manifest, predictions, assignments)
    small = next(group for group in report["groups"] if group["competition_season_id"] == "small-group")
    assert small["status"] == "not_evaluable"
    assert small["reason"] == "below_minimum_group_size"


def test_keeps_single_class_groups_not_evaluable():
    manifest = make_manifest()
    predictions, assignments = inputs(manifest)
    for row in manifest["rows"][:80]:
        row_id = row["fixture_id"]
        # Reassign all first-group targets to a separate class-pure group is not possible
        # with immutable manifest labels, so use the all-positive half below.
    # Build a valid manifest whose first competition-season group is all positive.
    rows = [dict(row) for row in manifest["rows"]]
    for row in rows[:80]:
        row["target"] = 1
    metadata = dict(manifest["metadata"])
    pure = build_dataset_manifest(metadata, rows)
    report = evaluate(pure)
    group = next(item for item in report["groups"] if item["competition_season_id"] == "league-a-2025")
    assert group["status"] == "not_evaluable"
    assert group["reason"] == "single_target_class"


def test_rejects_incomplete_group_assignments_and_predictions():
    manifest = make_manifest()
    predictions, assignments = inputs(manifest)
    with pytest.raises(ValueError, match="cover exactly"):
        evaluate(manifest, predictions, dict(list(assignments.items())[:-1]))
    with pytest.raises(ValueError, match="complete holdout"):
        evaluate(manifest, predictions[:-1], assignments)


def test_rejects_duplicate_and_invalid_probability():
    manifest = make_manifest()
    predictions, assignments = inputs(manifest)
    predictions[1]["fixture_id"] = predictions[0]["fixture_id"]
    with pytest.raises(ValueError, match="duplicate prediction"):
        evaluate(manifest, predictions, assignments)
    predictions, assignments = inputs(manifest)
    predictions[0]["probability"] = 1.2
    with pytest.raises(ValueError, match="finite probability"):
        evaluate(manifest, predictions, assignments)


def test_is_deterministic_under_prediction_ordering():
    manifest = make_manifest()
    predictions, assignments = inputs(manifest)
    first = evaluate(manifest, predictions, assignments)
    second = evaluate(manifest, list(reversed(predictions)), assignments)
    assert first == second
