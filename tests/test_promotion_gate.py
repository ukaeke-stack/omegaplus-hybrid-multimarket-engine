from datetime import datetime, timedelta, timezone
import copy
import pytest

from omegaplus_engine.validation.promotion_gate import evaluate_over25_promotion_gate

UTC = timezone.utc
DIGEST_A = "a" * 64
DIGEST_B = "b" * 64


def evaluation(*, windows=3, sample=200, brier_gain=0.02, log_gain=0.03):
    rows = []
    start = datetime(2025, 1, 1, tzinfo=UTC)
    for index in range(windows):
        left = start + timedelta(days=index * 31)
        right = left + timedelta(days=30)
        rows.append({
            "window_start_utc": left.isoformat().replace("+00:00", "Z"),
            "window_end_utc": right.isoformat().replace("+00:00", "Z"),
            "status": "scored",
            "missing_forecasts": 0,
            "forecasts_with_late_fit_cutoff": 0,
            "scored_forecasts": sample,
            "model_metrics": {"brier_score": 0.18, "log_loss": 0.52},
            "base_rate_metrics": {
                "brier_score": 0.18 + brier_gain,
                "log_loss": 0.52 + log_gain,
            },
        })
    return {
        "market": "over_2_5_goals",
        "evaluation_method": "rolling_origin_availability_aware",
        "windows": rows,
    }


def run(report, **kwargs):
    return evaluate_over25_promotion_gate(
        report, candidate_artifact_sha256=DIGEST_A,
        dataset_sha256=DIGEST_B, **kwargs,
    )


def test_passes_only_with_stable_improvement_across_all_windows():
    result = run(evaluation())
    assert result["research_quality_gate_passed"] is True
    assert result["all_windows_stable"] is True
    assert result["promotion_eligible"] is False
    assert result["deployment_authorized"] is False
    assert len(result["evidence_sha256"]) == 64


def test_rejects_too_few_windows_and_samples():
    with pytest.raises(ValueError, match="insufficient chronological"):
        run(evaluation(windows=2))
    with pytest.raises(ValueError, match="minimum sample"):
        run(evaluation(sample=99))


def test_rejects_insufficient_total_sample():
    with pytest.raises(ValueError, match="total validation sample"):
        run(evaluation(sample=100), minimum_total_sample=500)


def test_rejects_overlapping_or_out_of_order_windows():
    report = evaluation()
    report["windows"][1]["window_start_utc"] = report["windows"][0]["window_end_utc"]
    with pytest.raises(ValueError, match="overlap or be out of order"):
        run(report)


def test_rejects_missing_or_late_forecasts():
    report = evaluation()
    report["windows"][1]["missing_forecasts"] = 1
    with pytest.raises(ValueError, match="missing or temporally invalid"):
        run(report)


def test_rejects_any_window_without_both_metric_improvements():
    report = evaluation()
    report["windows"][2]["model_metrics"]["log_loss"] = 0.60
    result = run(report)
    assert result["research_quality_gate_passed"] is False
    assert result["all_windows_stable"] is False


def test_rejects_aggregate_improvement_below_policy_margin():
    result = run(evaluation(brier_gain=0.001), minimum_brier_improvement=0.005)
    assert result["research_quality_gate_passed"] is False


def test_rejects_wrong_market_and_invalid_digests():
    report = evaluation()
    report["market"] = "match_result_1x2"
    with pytest.raises(ValueError, match="only Over 2.5"):
        run(report)
    with pytest.raises(ValueError, match="SHA-256"):
        evaluate_over25_promotion_gate(
            evaluation(), candidate_artifact_sha256="not-a-digest",
            dataset_sha256=DIGEST_B,
        )


def test_evidence_digest_is_deterministic():
    first = run(evaluation())
    second = run(copy.deepcopy(evaluation()))
    assert first["evidence_sha256"] == second["evidence_sha256"]
