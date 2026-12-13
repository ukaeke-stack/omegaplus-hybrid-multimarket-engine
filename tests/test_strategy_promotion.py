from copy import deepcopy

from omegaplus_engine.strategy.promotion import (
    PromotionGatePolicy,
    assess_promotion_evidence,
)


def valid_evidence_sets():
    rolling = {
        "candidate_id": "candidate-a",
        "champion_candidate_id": "champion-a",
        "market_id": "over_2_5",
        "evidence_fingerprint": "sha256:" + "a" * 64,
        "promotion_eligible": False,
        "sample_size": 12,
        "forecast_rows": [{"match_id": f"rolling-{i}"} for i in range(12)],
        "folds": [
            {"fold_id": "fold-1", "evaluation_sample_size": 6, "training_match_ids": ["train-a"]},
            {"fold_id": "fold-2", "evaluation_sample_size": 6, "training_match_ids": ["train-b"]},
        ],
        "metrics": {
            "candidate": {
                "calibration": {"expected_calibration_error": 0.01},
                "by_competition": {"League": {"sample_size": 12, "brier_score": 0.10}},
            },
            "champion": {
                "by_competition": {"League": {"sample_size": 12, "brier_score": 0.11}},
            },
        },
        "paired_deltas": {
            "champion": {
                "brier_score_delta_confidence_interval": {"upper": -0.005},
                "log_loss_delta_confidence_interval": {"upper": -0.002},
            }
        },
    }

    def secondary(status, prefix, fingerprint):
        return {
            "candidate_id": "candidate-a",
            "champion_candidate_id": "champion-a",
            "market_id": "over_2_5",
            "status": status,
            **({"holdout_seal_id": "sealed-test-holdout-v1", "holdout_access_count": 1}
               if status == "protected_holdout_evaluation" else {}),
            "evidence_fingerprint": "sha256:" + fingerprint * 64,
            "sample_size": 3,
            "forecast_rows": [{"match_id": f"{prefix}-{i}"} for i in range(3)],
            "metrics": {"candidate": {"calibration": {"expected_calibration_error": 0.02}}},
            "paired_deltas": {
                "champion": {
                    "brier_score_delta_confidence_interval": {"upper": -0.001 if status == "protected_holdout_evaluation" else 0.005},
                    "log_loss_delta_confidence_interval": {"upper": -0.001 if status == "protected_holdout_evaluation" else 0.01},
                }
            },
        }

    return (
        rolling,
        secondary("protected_holdout_evaluation", "holdout", "b"),
        secondary("shadow_evaluation", "shadow", "c"),
    )


def small_policy():
    return PromotionGatePolicy(
        minimum_rolling_samples=10,
        minimum_rolling_folds=2,
        minimum_samples_per_fold=5,
        minimum_holdout_samples=3,
        minimum_shadow_samples=3,
        maximum_expected_calibration_error=0.05,
        maximum_segment_brier_regression=0.02,
        maximum_shadow_brier_regression=0.01,
        maximum_shadow_log_loss_regression=0.02,
    )


def test_promotion_gate_passes_only_when_all_three_evidence_sets_pass():
    rolling, holdout, shadow = valid_evidence_sets()
    result = assess_promotion_evidence(rolling, holdout, shadow, policy=small_policy())
    assert result["decision"] == "eligible"
    assert result["eligible_for_automatic_promotion"] is True
    assert result["status"] == "evidence_gate_only_no_deployment"
    assert result["reasons"] == []
    assert result["decision_fingerprint"].startswith("sha256:")


def test_promotion_gate_fails_closed_when_holdout_or_shadow_is_missing():
    rolling, _, _ = valid_evidence_sets()
    result = assess_promotion_evidence(rolling, None, None, policy=small_policy())
    assert result["eligible_for_automatic_promotion"] is False
    assert any("holdout evidence is missing" in reason for reason in result["reasons"])
    assert any("shadow evidence is missing" in reason for reason in result["reasons"])


def test_promotion_gate_rejects_reused_fixtures_across_evidence_sets():
    rolling, holdout, shadow = valid_evidence_sets()
    shadow = deepcopy(shadow)
    shadow["forecast_rows"][0]["match_id"] = holdout["forecast_rows"][0]["match_id"]
    result = assess_promotion_evidence(rolling, holdout, shadow, policy=small_policy())
    assert result["eligible_for_automatic_promotion"] is False
    assert "protected holdout and shadow fixtures overlap" in result["reasons"]


def test_promotion_gate_rejects_holdout_regression_and_low_calibration_quality():
    rolling, holdout, shadow = valid_evidence_sets()
    holdout["paired_deltas"]["champion"]["brier_score_delta_confidence_interval"]["upper"] = 0.02
    rolling["metrics"]["candidate"]["calibration"]["expected_calibration_error"] = 0.2
    result = assess_promotion_evidence(rolling, holdout, shadow, policy=small_policy())
    assert result["eligible_for_automatic_promotion"] is False
    assert any("rolling candidate calibration error" in reason for reason in result["reasons"])
    assert any("protected holdout does not demonstrate improvement in brier_score" in reason for reason in result["reasons"])



def test_promotion_gate_rejects_reopened_holdout():
    rolling, holdout, shadow = valid_evidence_sets()
    holdout["holdout_access_count"] = 2
    result = assess_promotion_evidence(rolling, holdout, shadow, policy=small_policy())
    assert result["eligible_for_automatic_promotion"] is False
    assert "protected holdout must be opened exactly once" in result["reasons"]



def test_promotion_gate_fails_closed_on_malformed_sample_and_segment_metrics():
    rolling, holdout, shadow = valid_evidence_sets()
    rolling["sample_size"] = "twelve"
    rolling["metrics"]["candidate"]["by_competition"]["League"]["brier_score"] = "not-a-number"
    result = assess_promotion_evidence(rolling, holdout, shadow, policy=small_policy())
    assert result["eligible_for_automatic_promotion"] is False
    assert any("rolling-origin sample size" in reason for reason in result["reasons"])
    assert any("competition segment Brier score is invalid" in reason for reason in result["reasons"])
