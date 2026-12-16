from datetime import datetime, timezone, timedelta
from dataclasses import replace

import pytest

from omegaplus_engine.calibration.platt import fit_over_2_5_platt_calibrator
from omegaplus_engine.evaluation.calibrated_over25_holdout import evaluate_over_2_5_calibrator

FIT = datetime(2025, 1, 1, tzinfo=timezone.utc)
CAL_END = datetime(2025, 3, 1, tzinfo=timezone.utc)
TEST_END = datetime(2025, 5, 1, tzinfo=timezone.utc)


def artifact():
    labels = [0, 0, 1, 1, 0, 1, 0, 1]
    probs = [0.15, 0.25, 0.35, 0.45, 0.55, 0.65, 0.75, 0.85]
    ids = [f"c{i}" for i in range(8)]
    times = [FIT + timedelta(days=2 + i) for i in range(8)]
    return fit_over_2_5_platt_calibrator(
        labels=labels, probabilities=probs, match_ids=ids, kickoff_times_utc=times,
        model_training_fingerprint="a" * 64, model_fit_cutoff_utc=FIT,
        calibration_cutoff_utc=CAL_END, training_authorized=True, minimum_rows=8,
    )


def args():
    labels = [0, 1, 0, 1, 0, 1, 0, 1]
    probs = [0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9]
    ids = [f"t{i}" for i in range(8)]
    times = [CAL_END + timedelta(days=1 + i) for i in range(8)]
    return dict(labels=labels, raw_probabilities=probs, match_ids=ids,
                kickoff_times_utc=times, evaluation_cutoff_utc=TEST_END,
                minimum_rows=8)


def test_compares_frozen_raw_and_calibrated_probabilities():
    result = evaluate_over_2_5_calibrator(artifact(), **args())
    assert result["market_scope"] == "over_2_5"
    assert result["raw_metrics"]["sample_size"] == 8
    assert result["calibrated_metrics"]["sample_size"] == 8
    assert result["scored_rows"][0]["calibrated_probability"] != result["scored_rows"][0]["raw_probability"]
    assert result["promotion_eligible"] is False
    assert result["production_authorized"] is False
    assert result["evidence_fingerprint"].startswith("sha256:")


def test_rejects_calibration_overlap_duplicates_unsorted_and_late_rows():
    base = args()
    base["kickoff_times_utc"][0] = CAL_END - timedelta(seconds=1)
    with pytest.raises(ValueError, match="overlaps calibration"):
        evaluate_over_2_5_calibrator(artifact(), **base)
    base = args()
    base["match_ids"][1] = base["match_ids"][0]
    with pytest.raises(ValueError, match="unique"):
        evaluate_over_2_5_calibrator(artifact(), **base)
    base = args()
    base["kickoff_times_utc"][0], base["kickoff_times_utc"][1] = base["kickoff_times_utc"][1], base["kickoff_times_utc"][0]
    with pytest.raises(ValueError, match="chronologically"):
        evaluate_over_2_5_calibrator(artifact(), **base)
    base = args()
    base["kickoff_times_utc"][-1] = TEST_END
    with pytest.raises(ValueError, match="not before"):
        evaluate_over_2_5_calibrator(artifact(), **base)


def test_rejects_unauthorized_artifact_and_invalid_probabilities():
    frozen = replace(artifact(), production_authorized=True)
    with pytest.raises(PermissionError, match="downstream authorization"):
        evaluate_over_2_5_calibrator(frozen, **args())
    base = args()
    base["raw_probabilities"][0] = float("nan")
    with pytest.raises(ValueError, match="finite probability"):
        evaluate_over_2_5_calibrator(artifact(), **base)


def test_rejects_short_holdout_and_invalid_cutoff():
    base = args()
    base["minimum_rows"] = 9
    with pytest.raises(ValueError, match="at least"):
        evaluate_over_2_5_calibrator(artifact(), **base)
    base = args()
    base["evaluation_cutoff_utc"] = CAL_END
    with pytest.raises(ValueError, match="later than calibration"):
        evaluate_over_2_5_calibrator(artifact(), **base)
