from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.strategy.market_metrics import (
    BinaryForecast,
    compare_paired_binary_markets,
    score_binary_market,
)


BASE = datetime(2026, 1, 1, tzinfo=timezone.utc)


def row(match_id, probability, outcome, *, market="btts", model="model-a",
        fold="fold-1", kickoff=BASE + timedelta(days=1), issued=BASE):
    return BinaryForecast(match_id, market, kickoff, issued, probability,
                          outcome, model, fold)


def test_scores_one_market_and_reports_reliability_without_promotion():
    result = score_binary_market([
        row("m1", 0.8, True),
        row("m2", 0.2, False),
        row("m3", 0.7, True),
    ], market_id="btts", minimum_samples=3)
    assert result["market_id"] == "btts"
    assert result["sample_size"] == 3
    # Mean squared error: (0.2² + 0.2² + 0.3²) / 3.
    assert result["brier_score"] == pytest.approx(0.05666666666666667)
    assert result["promotion_eligible"] is False
    assert result["evaluation_status"] == "research_only"
    assert result["calibration"]["bin_count"] == 10


def test_rejects_mixed_markets_duplicate_fixtures_and_mixed_models():
    with pytest.raises(ValueError, match="exact requested market"):
        score_binary_market([row("m1", 0.5, True), row("m2", 0.5, False, market="over_2_5")],
                            market_id="btts")
    with pytest.raises(ValueError, match="duplicate"):
        score_binary_market([row("m1", 0.5, True), row("m1", 0.4, False)], market_id="btts")
    with pytest.raises(ValueError, match="single model fingerprint"):
        score_binary_market([row("m1", 0.5, True), row("m2", 0.4, False, model="model-b")],
                            market_id="btts")


def test_rejects_post_kickoff_and_invalid_probability_or_label():
    with pytest.raises(ValueError, match="strictly before kickoff"):
        row("m1", 0.5, True, issued=BASE + timedelta(days=1))
    with pytest.raises(ValueError, match="probability"):
        row("m1", 1.1, True)
    with pytest.raises(ValueError, match="settled boolean"):
        row("m1", 0.5, 1)


def test_paired_comparison_requires_identical_fixtures_and_fold_assignments():
    candidate = [row("m1", 0.8, True), row("m2", 0.2, False)]
    benchmark = [row("m1", 0.6, True, model="baseline"),
                 row("m2", 0.4, False, model="baseline")]
    result = compare_paired_binary_markets(candidate, benchmark, market_id="btts")
    assert result["sample_size"] == 2
    assert result["brier_score_difference_candidate_minus_benchmark"] < 0
    assert result["promotion_eligible"] is False

    with pytest.raises(ValueError, match="identical fixtures"):
        compare_paired_binary_markets(candidate, benchmark[:1], market_id="btts")
    wrong_fold = [row("m1", 0.6, True, model="baseline", fold="fold-2"),
                  row("m2", 0.4, False, model="baseline")]
    with pytest.raises(ValueError, match="fold assignments"):
        compare_paired_binary_markets(candidate, wrong_fold, market_id="btts")


def test_minimum_sample_and_calibration_contracts_fail_closed():
    with pytest.raises(ValueError, match="insufficient"):
        score_binary_market([row("m1", 0.5, True)], market_id="btts", minimum_samples=2)
    with pytest.raises(ValueError, match="calibration_bins"):
        score_binary_market([row("m1", 0.5, True)], market_id="btts", calibration_bins=1)
