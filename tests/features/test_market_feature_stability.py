import copy
import pytest

from omegaplus_engine.features.market_feature_stability import audit_market_feature_stability


def _windows():
    result = []
    for window_no in range(3):
        rows = []
        for i in range(40):
            target = int(i >= 20)
            rows.append({
                "row_id": f"w{window_no}-r{i}",
                "features": {
                    "stable_signal": float(i + window_no * 2),
                    "reversing_signal": float(i if window_no != 1 else -i),
                    "noise": float((i * 13 + window_no) % 19),
                },
                "targets": {"over_2_5": target},
            })
        result.append({
            "window_id": f"period-{window_no}",
            "start_time": f"2025-0{window_no + 1}-01T00:00:00Z",
            "end_time": f"2025-0{window_no + 2}-01T00:00:00Z",
            "rows": rows,
        })
    return result


def test_reports_window_rankings_and_stability_evidence():
    report = audit_market_feature_stability(_windows(), market_ids=["over_2_5"], minimum_class_samples=2)
    market = report["markets"][0]
    stable = next(item for item in market["features"] if item["feature"] == "stable_signal")
    assert stable["supported_window_count"] == 3
    assert stable["association_sign_stable"] is True
    assert len(market["pairwise_window_comparisons"]) == 3
    assert report["held_out_validation_or_test_data_used"] is False


def test_deterministic_and_non_mutating():
    windows = _windows()
    before = copy.deepcopy(windows)
    first = audit_market_feature_stability(windows, market_ids=["over_2_5"], minimum_class_samples=2)
    second = audit_market_feature_stability(windows, market_ids=["over_2_5"], minimum_class_samples=2)
    assert first["report_fingerprint"] == second["report_fingerprint"]
    assert windows == before


def test_rejects_overlapping_or_unordered_windows():
    windows = _windows()
    windows[1]["start_time"] = "2025-01-15T00:00:00Z"
    with pytest.raises(ValueError, match="chronological"):
        audit_market_feature_stability(windows, market_ids=["over_2_5"])


def test_rejects_duplicate_row_ids_across_windows():
    windows = _windows()
    windows[1]["rows"][0]["row_id"] = windows[0]["rows"][0]["row_id"]
    with pytest.raises(ValueError, match="unique across"):
        audit_market_feature_stability(windows, market_ids=["over_2_5"])


def test_rejects_unknown_market_and_invalid_timezone():
    with pytest.raises(KeyError):
        audit_market_feature_stability(_windows(), market_ids=["unknown"])
    windows = _windows()
    windows[0]["start_time"] = "2025-01-01T00:00:00"
    with pytest.raises(ValueError, match="timezone"):
        audit_market_feature_stability(windows, market_ids=["over_2_5"])


def test_rejects_duplicate_window_ids():
    windows = _windows()
    windows[1]["window_id"] = windows[0]["window_id"]
    with pytest.raises(ValueError, match="window_id"):
        audit_market_feature_stability(windows, market_ids=["over_2_5"])
