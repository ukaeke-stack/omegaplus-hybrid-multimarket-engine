from datetime import datetime, timedelta, timezone
import math

import pytest

from omegaplus_engine.models.over25_logistic import (
    FEATURES, Over25TrainingRow, fit_over25_logistic_candidate,
)

UTC = timezone.utc
CUTOFF = datetime(2025, 1, 1, tzinfo=UTC)
FP = "a" * 64


def rows(count=240):
    result = []
    start = CUTOFF - timedelta(days=count)
    for i in range(count):
        # A deterministic learnable relationship with both classes.
        high = i % 4 in (0, 1)
        values = {
            "home_goals_for_avg": 1.8 if high else 0.8,
            "home_goals_against_avg": 1.2 if high else 0.7,
            "away_goals_for_avg": 1.5 if high else 0.6,
            "away_goals_against_avg": 1.1 if high else 0.8,
            "competition_goals_per_match": 2.9 if high else 1.8,
        }
        result.append(Over25TrainingRow(
            match_id=f"m{i}", kickoff_utc=start + timedelta(days=i),
            features=values, label=int(high),
        ))
    return tuple(result)


def fit(data=None):
    return fit_over25_logistic_candidate(
        data or rows(), dataset_fingerprint=FP, fit_cutoff_utc=CUTOFF,
        training_authorized=True,
    )


def test_candidate_fits_and_predicts_bounded_probabilities():
    candidate = fit()
    low = rows()[2].features
    high = rows()[0].features
    p_low, p_high = candidate.predict_probability(low), candidate.predict_probability(high)
    assert 0 <= p_low <= 1
    assert 0 <= p_high <= 1
    assert p_high > p_low
    assert candidate.evaluation_authorized is False
    assert candidate.forecasting_authorized is False
    assert candidate.production_authorized is False
    assert len(candidate.training_fingerprint) == 64


def test_fit_is_deterministic():
    assert fit().training_fingerprint == fit().training_fingerprint
    assert fit().coefficients == fit().coefficients


def test_requires_explicit_training_authorization():
    with pytest.raises(PermissionError):
        fit_over25_logistic_candidate(
            rows(), dataset_fingerprint=FP, fit_cutoff_utc=CUTOFF
        )


def test_rejects_bad_fingerprint_and_small_dataset():
    with pytest.raises(ValueError, match="SHA-256"):
        fit_over25_logistic_candidate(
            rows(), dataset_fingerprint="bad", fit_cutoff_utc=CUTOFF,
            training_authorized=True,
        )
    with pytest.raises(ValueError, match="at least"):
        fit_over25_logistic_candidate(
            rows(30), dataset_fingerprint=FP, fit_cutoff_utc=CUTOFF,
            training_authorized=True,
        )


def test_rejects_future_or_unsorted_rows_and_duplicate_ids():
    data = list(rows())
    data[-1] = Over25TrainingRow("future", CUTOFF, data[-1].features, 1)
    with pytest.raises(ValueError, match="before fit cutoff"):
        fit(tuple(data))
    data = list(rows())
    data[10], data[11] = data[11], data[10]
    with pytest.raises(ValueError, match="chronologically"):
        fit(tuple(data))
    data = list(rows())
    data[1] = Over25TrainingRow(data[0].match_id, data[1].kickoff_utc, data[1].features, data[1].label)
    with pytest.raises(ValueError, match="unique"):
        fit(tuple(data))


def test_rejects_missing_extra_nonfinite_and_negative_features():
    base = dict(rows()[0].features)
    missing = dict(base)
    missing.pop(FEATURES[0])
    with pytest.raises(ValueError, match="exactly"):
        fit(tuple([Over25TrainingRow(f"x{i}", CUTOFF-timedelta(days=240-i), missing, i%2) for i in range(240)]))
    invalid = dict(base)
    invalid[FEATURES[0]] = math.nan
    with pytest.raises(ValueError, match="finite"):
        fit(tuple([Over25TrainingRow(f"x{i}", CUTOFF-timedelta(days=240-i), invalid, i%2) for i in range(240)]))
