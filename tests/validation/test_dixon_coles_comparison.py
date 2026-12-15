import hashlib
import json
import math

import pytest

from omegaplus_engine.validation.dixon_coles_comparison import (
    compare_dixon_coles_validation,
)


def _fingerprint(payload):
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return "sha256:" + hashlib.sha256(raw.encode()).hexdigest()


def refresh_fingerprint(data):
    payload = {key: value for key, value in data.items()
               if key not in {"evidence_fingerprint", "status", "limitations"}}
    data["evidence_fingerprint"] = _fingerprint(payload)


def artifact(count=120):
    rows = []
    for i in range(count):
        outcome = i % 2
        candidate_probability = 0.7 if outcome else 0.3
        baseline_probability = 0.6 if outcome else 0.4
        rows.append({
            "match_id": f"m{i}",
            "outcome_over_2_5": outcome,
            "candidate_probability": candidate_probability,
            "baseline_probability": baseline_probability,
            "candidate_brier": (candidate_probability - outcome) ** 2,
            "baseline_brier": (baseline_probability - outcome) ** 2,
            "candidate_log_loss": -math.log(candidate_probability if outcome else 1-candidate_probability),
            "baseline_log_loss": -math.log(baseline_probability if outcome else 1-baseline_probability),
        })
    payload = {
        "evaluation_schema": "omegaplus-dixon-coles-validation-v1",
        "market_id": "over_2_5",
        "fit_dataset_fingerprint": "a" * 64,
        "readiness_audit_fingerprint": "b" * 64,
        "validation_dataset_fingerprint": "c" * 64,
        "fit_cutoff_utc": "2026-01-01T00:00:00+00:00",
        "sample_size": count,
        "candidate": {"rho": -0.05, "brier_score": 0.09, "log_loss": 0.35667494393873245},
        "baseline": {"rho": 0.0, "brier_score": 0.16, "log_loss": 0.5108256237659907},
        "improvement": {"brier_score_reduction": 0.07, "log_loss_reduction": 0.15415067982725825},
        "calibration_bins": [],
        "scored_rows": rows,
        "training_validation_overlap": False,
        "test_partition_accessed": False,
        "promotion_eligible": False,
    }
    return {
        **payload,
        "evidence_fingerprint": _fingerprint(payload),
        "status": "validation_evaluation_only",
        "limitations": [],
    }


def test_reports_paired_bootstrap_and_permutation_diagnostics():
    result = compare_dixon_coles_validation(
        artifact(), bootstrap_resamples=500, permutation_resamples=500,
        random_seed=7,
    )
    assert result["sample_size"] == 120
    assert result["market_id"] == "over_2_5"
    assert result["promotion_eligible"] is False
    assert result["test_partition_accessed"] is False
    brier = result["metrics"]["brier"]
    assert brier["mean_loss_reduction"] > 0
    assert brier["bootstrap_confidence_interval"]["lower"] > 0
    assert 0 < brier["paired_sign_flip_permutation"]["two_sided_p_value"] <= 1
    assert brier["candidate_better_match_fraction"] == 1.0


def test_is_reproducible_for_fixed_seed():
    kwargs = {"bootstrap_resamples": 300, "permutation_resamples": 300, "random_seed": 19}
    first = compare_dixon_coles_validation(artifact(), **kwargs)
    second = compare_dixon_coles_validation(artifact(), **kwargs)
    assert first == second


def test_rejects_invalid_market_or_authorization_flags():
    data = artifact()
    data["market_id"] = "btts_yes"
    with pytest.raises(ValueError, match="Over 2.5"):
        compare_dixon_coles_validation(data)
    data = artifact()
    data["promotion_eligible"] = True
    with pytest.raises(ValueError, match="boundary flags"):
        compare_dixon_coles_validation(data)


def test_rejects_tampered_evaluation_payload():
    data = artifact()
    data["scored_rows"][0]["candidate_probability"] = 0.99
    with pytest.raises(ValueError, match="evidence_fingerprint"):
        compare_dixon_coles_validation(data)


def test_rejects_score_fields_inconsistent_with_probability():
    data = artifact()
    data["scored_rows"][0]["candidate_brier"] = 0.0
    refresh_fingerprint(data)
    with pytest.raises(ValueError, match="inconsistent"):
        compare_dixon_coles_validation(data)


def test_rejects_invalid_score_rows_and_sample_size():
    data = artifact()
    data["scored_rows"][0]["candidate_brier"] = float("nan")
    with pytest.raises(ValueError):
        compare_dixon_coles_validation(data)
    data = artifact(10)
    with pytest.raises(ValueError, match="below minimum_sample_size"):
        compare_dixon_coles_validation(data)


def test_rejects_duplicate_ids_and_bad_resampling_parameters():
    data = artifact()
    data["scored_rows"][1]["match_id"] = data["scored_rows"][0]["match_id"]
    refresh_fingerprint(data)
    with pytest.raises(ValueError, match="unique"):
        compare_dixon_coles_validation(data)
    with pytest.raises(ValueError, match="bootstrap_resamples"):
        compare_dixon_coles_validation(artifact(), bootstrap_resamples=10)
