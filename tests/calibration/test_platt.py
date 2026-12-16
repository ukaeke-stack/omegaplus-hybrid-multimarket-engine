from datetime import datetime, timezone, timedelta

import pytest

from omegaplus_engine.calibration.platt import fit_over_2_5_platt_calibrator

FIT = datetime(2025, 1, 1, tzinfo=timezone.utc)
CAL_END = datetime(2025, 3, 1, tzinfo=timezone.utc)
FP = "a" * 64


def sample():
    labels = [0, 0, 1, 1, 0, 1, 0, 1]
    probabilities = [0.15, 0.25, 0.35, 0.45, 0.55, 0.65, 0.75, 0.85]
    ids = [f"m{i}" for i in range(len(labels))]
    times = [FIT + timedelta(days=2 + i) for i in range(len(labels))]
    return labels, probabilities, ids, times


def fit(**overrides):
    labels, probs, ids, times = sample()
    args = dict(
        labels=labels, probabilities=probs, match_ids=ids, kickoff_times_utc=times,
        model_training_fingerprint=FP, model_fit_cutoff_utc=FIT,
        calibration_cutoff_utc=CAL_END, training_authorized=True, minimum_rows=8,
    )
    args.update(overrides)
    return fit_over_2_5_platt_calibrator(**args)


def test_fits_deterministic_calibrator_and_preserves_permissions():
    first = fit()
    second = fit()
    assert first.slope == pytest.approx(second.slope)
    assert first.intercept == pytest.approx(second.intercept)
    assert first.calibration_fingerprint == second.calibration_fingerprint
    assert first.market_scope == "over_2_5"
    assert first.sample_size == 8
    assert 0 <= first.calibrate(0.4) <= 1
    assert first.forecasting_authorized is False
    assert first.production_authorized is False


def test_requires_explicit_training_approval_and_both_classes():
    with pytest.raises(PermissionError, match="training_authorized"):
        fit(training_authorized=False)
    with pytest.raises(ValueError, match="both positive and negative"):
        fit(labels=[1] * 8)


def test_rejects_training_overlap_duplicate_and_future_rows():
    labels, probs, ids, times = sample()
    times[0] = FIT - timedelta(seconds=1)
    with pytest.raises(ValueError, match="overlaps"):
        fit(kickoff_times_utc=times)
    labels, probs, ids, times = sample()
    ids[1] = ids[0]
    with pytest.raises(ValueError, match="unique"):
        fit(match_ids=ids)
    labels, probs, ids, times = sample()
    times[-1] = CAL_END
    with pytest.raises(ValueError, match="not before"):
        fit(kickoff_times_utc=times)


def test_rejects_unsorted_invalid_probabilities_and_bad_fingerprint():
    labels, probs, ids, times = sample()
    times[0], times[1] = times[1], times[0]
    with pytest.raises(ValueError, match="chronologically"):
        fit(kickoff_times_utc=times)
    labels, probs, ids, times = sample()
    probs[0] = float("nan")
    with pytest.raises(ValueError, match="finite probability"):
        fit(probabilities=probs)
    with pytest.raises(ValueError, match="SHA-256"):
        fit(model_training_fingerprint="bad")


def test_rejects_insufficient_calibration_rows():
    labels, probs, ids, times = sample()
    with pytest.raises(ValueError, match="at least"):
        fit(labels=labels[:4], probabilities=probs[:4], match_ids=ids[:4],
            kickoff_times_utc=times[:4])
