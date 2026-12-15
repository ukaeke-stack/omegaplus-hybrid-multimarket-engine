import copy
import pytest

from omegaplus_engine.features.market_feature_sensitivity import audit_market_feature_sensitivity


def _rows():
    rows = []
    for i in range(60):
        target = int(i >= 30)
        rows.append({
            "row_id": f"row-{i}",
            "features": {
                "strong": float(i),
                "sparse": None if i < 18 else float(i),
                "weak": float((i * 7) % 23),
            },
            "targets": {"over_2_5": target},
        })
    return rows


def _scenarios():
    return [
        {"scenario_id": "strict", "minimum_class_samples": 5,
         "minimum_feature_samples": 20, "maximum_missing_rate": 0.10, "top_k": 1},
        {"scenario_id": "permissive", "minimum_class_samples": 3,
         "minimum_feature_samples": 10, "maximum_missing_rate": 0.50, "top_k": 3},
    ]


def test_reports_configuration_sensitivity_and_missingness():
    report = audit_market_feature_sensitivity(
        _rows(), market_ids=["over_2_5"], scenarios=_scenarios()
    )
    strict = report["scenarios"][0]["markets"][0]
    permissive = report["scenarios"][1]["markets"][0]
    assert "sparse" not in strict["selected_feature_names"]
    assert "sparse" in permissive["selected_feature_names"]
    assert len(report["pairwise_scenario_comparisons"]) == 1
    assert report["held_out_data_used"] is False


def test_deterministic_and_non_mutating():
    rows = _rows()
    before = copy.deepcopy(rows)
    first = audit_market_feature_sensitivity(rows, market_ids=["over_2_5"], scenarios=_scenarios())
    second = audit_market_feature_sensitivity(rows, market_ids=["over_2_5"], scenarios=_scenarios())
    assert first["report_fingerprint"] == second["report_fingerprint"]
    assert rows == before


def test_rejects_duplicate_scenario_ids_and_invalid_thresholds():
    scenarios = _scenarios()
    scenarios[1]["scenario_id"] = scenarios[0]["scenario_id"]
    with pytest.raises(ValueError, match="scenario_id"):
        audit_market_feature_sensitivity(_rows(), market_ids=["over_2_5"], scenarios=scenarios)
    scenarios = _scenarios()
    scenarios[0]["maximum_missing_rate"] = 1.5
    with pytest.raises(ValueError, match="maximum_missing_rate"):
        audit_market_feature_sensitivity(_rows(), market_ids=["over_2_5"], scenarios=scenarios)


def test_rejects_duplicate_rows_unknown_markets_and_invalid_targets():
    rows = _rows()
    rows[1]["row_id"] = rows[0]["row_id"]
    with pytest.raises(ValueError, match="row_id"):
        audit_market_feature_sensitivity(rows, market_ids=["over_2_5"], scenarios=_scenarios())
    with pytest.raises(KeyError):
        audit_market_feature_sensitivity(_rows(), market_ids=["not_a_market"], scenarios=_scenarios())
    rows = _rows()
    rows[0]["targets"]["over_2_5"] = True
    with pytest.raises(ValueError, match="target"):
        audit_market_feature_sensitivity(rows, market_ids=["over_2_5"], scenarios=_scenarios())
