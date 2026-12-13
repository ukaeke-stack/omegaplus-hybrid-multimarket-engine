from __future__ import annotations

import pytest

from omegaplus_engine.evaluation.shadow_monitoring import build_shadow_monitoring_report


def _record(market, outcomes, raw, calibrated, winner, state="settled"):
    return {
        "market_id": market,
        "model_version": "v1",
        "outcomes": outcomes,
        "raw_probabilities": raw,
        "probabilities": calibrated,
        "winning_selection": winner,
        "settlement_status": state,
    }


def test_reports_each_market_separately_and_keeps_missingness_visible():
    rows = [
        _record("over_2_5", ["over", "under"], {"over": .6, "under": .4},
                {"over": .7, "under": .3}, "over"),
        _record("over_2_5", ["over", "under"], {"over": .4, "under": .6},
                {"over": .45, "under": .55}, "under"),
        _record("over_2_5", ["over", "under"], {"over": .5, "under": .5},
                {"over": .5, "under": .5}, None, "voided"),
        _record("match_result_1x2", ["home", "draw", "away"],
                {"home": .5, "draw": .25, "away": .25},
                {"home": .45, "draw": .3, "away": .25}, "draw"),
        _record("match_result_1x2", ["home", "draw", "away"],
                {"home": .4, "draw": .3, "away": .3},
                {"home": .4, "draw": .3, "away": .3}, None, "unresolved"),
        _record("match_result_1x2", ["home", "draw", "away"],
                {"home": .4, "draw": .3, "away": .3},
                {"home": .4, "draw": .3, "away": .3}, None, "unsettled"),
    ]
    report = build_shadow_monitoring_report(rows)
    assert report["production_approval"] is False
    assert len(report["market_groups"]) == 2
    by_market = {item["market_id"]: item for item in report["market_groups"]}
    over = by_market["over_2_5"]
    result = by_market["match_result_1x2"]
    assert over["coverage"]["forecast_records"] == 3
    assert over["coverage"]["scored_records"] == 2
    assert over["coverage"]["voided_records"] == 1
    assert result["coverage"]["scored_records"] == 1
    assert result["coverage"]["unresolved_records"] == 1
    assert result["coverage"]["unsettled_records"] == 1
    assert report["totals"]["forecast_records"] == 6


def test_rejects_mixed_outcome_contract_within_same_market_version():
    rows = [
        _record("match_result_1x2", ["home", "draw", "away"],
                {"home": .5, "draw": .25, "away": .25},
                {"home": .5, "draw": .25, "away": .25}, "home"),
        _record("match_result_1x2", ["home", "away"],
                {"home": .6, "away": .4}, {"home": .6, "away": .4}, "home"),
    ]
    with pytest.raises(ValueError, match="outcome universe"):
        build_shadow_monitoring_report(rows)


def test_rejects_probability_contract_mismatch_for_settled_record():
    row = _record("over_2_5", ["over", "under"], {"over": 1.0},
                  {"over": .7, "under": .3}, "over")
    with pytest.raises(ValueError, match="exactly the declared labels"):
        build_shadow_monitoring_report([row])


def test_empty_report_is_well_formed():
    report = build_shadow_monitoring_report([])
    assert report["market_groups"] == []
    assert report["totals"]["forecast_records"] == 0



@pytest.mark.parametrize("bad_state", [[], {}])
def test_rejects_unhashable_settlement_status(bad_state):
    row = _record("over_2_5", ["over", "under"], {"over": .6, "under": .4},
                  {"over": .6, "under": .4}, "over")
    row["settlement_status"] = bad_state
    with pytest.raises(ValueError, match="settlement_status"):
        build_shadow_monitoring_report([row])


def test_rejects_unhashable_outcome_label_with_value_error():
    row = _record("over_2_5", ["over", "under"], {"over": .6, "under": .4},
                  {"over": .6, "under": .4}, "over")
    row["outcomes"] = ["over", []]
    with pytest.raises(ValueError, match="outcome labels"):
        build_shadow_monitoring_report([row])
