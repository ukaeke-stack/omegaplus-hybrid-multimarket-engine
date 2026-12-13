import pytest
from omegaplus_engine.evaluation.market_readiness import MarketReadinessPolicy, assess_market_readiness, assess_market_readiness_batch

def evidence(**updates):
    data = {
        "market_contract_valid": True, "point_in_time_provenance": True,
        "settlement_reconciled": True, "leakage_checks_passed": True,
        "independent_final_test": True, "validation_observations": 250,
        "final_test_observations": 150, "rolling_origins": 4,
        "bookmaker_benchmark_observations": 150, "final_test_log_loss": 0.58,
        "final_test_brier_score": 0.19, "final_test_calibration_error": 0.02,
        "model_minus_bookmaker_log_loss": -0.03, "model_minus_bookmaker_brier_score": -0.01,
    }
    data.update(updates)
    return data

def test_passes_to_shadow_candidate_not_production():
    result = assess_market_readiness("match_winner", evidence())
    assert result["readiness_status"] == "shadow_candidate"
    assert result["production_approved"] is False
    assert result["human_review_required"] is True

def test_provenance_failure_blocks_market():
    result = assess_market_readiness("over_2_5", evidence(point_in_time_provenance=False))
    assert result["readiness_status"] == "blocked"

def test_insufficient_sample_keeps_market_research_only():
    result = assess_market_readiness("btts", evidence(final_test_observations=20))
    assert result["readiness_status"] == "research_only"

def test_bookmaker_underperformance_keeps_market_research_only():
    result = assess_market_readiness("over_1_5", evidence(model_minus_bookmaker_log_loss=0.01))
    assert result["readiness_status"] == "research_only"

def test_poor_calibration_keeps_market_research_only():
    result = assess_market_readiness("over_3_5", evidence(final_test_calibration_error=0.12))
    assert result["readiness_status"] == "research_only"

def test_requires_explicit_gate_flags():
    data = evidence()
    del data["settlement_reconciled"]
    with pytest.raises(ValueError, match="explicitly true or false"):
        assess_market_readiness("draw", data)

def test_batch_keeps_market_statuses_separate():
    result = assess_market_readiness_batch({"over_2_5": evidence(), "correct_score": evidence(market_contract_valid=False)})
    assert result["status_counts"] == {"blocked": 1, "research_only": 0, "shadow_candidate": 1}
    assert result["production_approved"] is False

def test_rejects_negative_metric_and_bad_policy():
    with pytest.raises(ValueError, match="non-negative"):
        assess_market_readiness("btts", evidence(final_test_brier_score=-0.1))
    with pytest.raises(ValueError, match="positive integer"):
        MarketReadinessPolicy(minimum_rolling_origins=0)
