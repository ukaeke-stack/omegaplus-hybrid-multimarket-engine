import pytest

from omegaplus_engine.features.market_inputs import (
    requirements_for_market, validate_market_feature_inputs,
)


def rows():
    keys = [
        ("home_goals_for_avg", "team", "home"),
        ("home_goals_against_avg", "team", "home"),
        ("away_goals_for_avg", "team", "away"),
        ("away_goals_against_avg", "team", "away"),
        ("competition_goals_per_match", "competition", "league-a"),
    ]
    return [
        {"observation_id": f"obs-{i}", "feature_key": key,
         "domain": "team_statistics", "scope_type": scope,
         "scope_id": entity, "value": 1.5}
        for i, (key, scope, entity) in enumerate(keys)
    ]


def test_over_2_5_has_explicit_reviewed_contract():
    requirements = requirements_for_market("over_2_5")
    assert len(requirements) == 5
    result = validate_market_feature_inputs("over_2_5", rows())
    assert result["valid"] is True
    assert result["production_ready"] is False
    assert result["accepted_count"] == 5


def test_missing_required_input_fails_closed():
    result = validate_market_feature_inputs("over_2_5", rows()[:-1])
    assert result["valid"] is False
    assert result["missing"][0]["feature_key"] == "competition_goals_per_match"


def test_null_is_missing_but_zero_is_valid():
    values = rows()
    values[0]["value"] = 0
    assert validate_market_feature_inputs("over_2_5", values)["valid"] is True
    values[0]["value"] = None
    result = validate_market_feature_inputs("over_2_5", values)
    assert result["valid"] is False


def test_inplay_inputs_are_rejected_from_prematch_contract():
    values = rows() + [{
        "observation_id": "live-1", "feature_key": "live_pressure",
        "domain": "in_play_odds", "scope_type": "match",
        "scope_id": "match-1", "value": 0.7,
    }]
    result = validate_market_feature_inputs("over_2_5", values)
    assert result["valid"] is True
    assert result["rejected"][0]["reason"].startswith("in-play")


def test_unmapped_or_wrong_scope_inputs_do_not_satisfy_requirements():
    values = rows()
    values[0]["scope_type"] = "match"
    result = validate_market_feature_inputs("over_2_5", values)
    assert result["valid"] is False


def test_duplicate_feature_input_is_rejected():
    values = rows()
    values.append(dict(values[0], observation_id="duplicate"))
    with pytest.raises(ValueError, match="duplicate market feature"):
        validate_market_feature_inputs("over_2_5", values)


def test_invalid_values_and_negative_averages_are_rejected():
    values = rows()
    values[0]["value"] = "1.2"
    with pytest.raises(ValueError, match="numeric"):
        validate_market_feature_inputs("over_2_5", values)
    values = rows()
    values[0]["value"] = -0.1
    with pytest.raises(ValueError, match="cannot be negative"):
        validate_market_feature_inputs("over_2_5", values)


def test_planned_markets_have_no_enabled_feature_contract():
    with pytest.raises(ValueError, match="planned"):
        requirements_for_market("match_result_1x2")


def test_unknown_market_rejected_by_catalog():
    with pytest.raises(KeyError, match="Unknown market_id"):
        requirements_for_market("made_up_market")
