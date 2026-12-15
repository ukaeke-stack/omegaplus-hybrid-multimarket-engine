import pytest
from omegaplus_engine.features.market_inputs import requirements_for_market, validate_market_feature_inputs

def rows():
    keys = [
        ("home_goals_for_avg", "team", "team-home"),
        ("home_goals_against_avg", "team", "team-home"),
        ("away_goals_for_avg", "team", "team-away"),
        ("away_goals_against_avg", "team", "team-away"),
        ("competition_goals_per_match", "competition", "league-a"),
    ]
    return [
        {"observation_id": f"obs-{i}", "target_match_id": "match-1",
         "feature_key": key, "domain": "team_statistics", "scope_type": scope,
         "scope_id": entity, "value": 1.5}
        for i, (key, scope, entity) in enumerate(keys)
    ]

def validate(values):
    return validate_market_feature_inputs(
        "over_2_5", values, target_match_id="match-1",
        home_team_id="team-home", away_team_id="team-away", competition_id="league-a")

def test_over_2_5_has_explicit_reviewed_contract():
    assert len(requirements_for_market("over_2_5")) == 5
    result = validate(rows())
    assert result["valid"] is True and result["production_ready"] is False
    assert result["accepted_count"] == 5

def test_missing_required_input_fails_closed():
    result = validate(rows()[:-1])
    assert result["valid"] is False
    assert result["missing"][0]["feature_key"] == "competition_goals_per_match"

def test_null_is_missing_but_zero_is_valid():
    values = rows(); values[0]["value"] = 0
    assert validate(values)["valid"] is True
    values[0]["value"] = None
    assert validate(values)["valid"] is False

def test_inplay_inputs_are_rejected_from_prematch_contract():
    values = rows() + [{"observation_id":"live-1","target_match_id":"match-1",
        "feature_key":"live_pressure","domain":"in_play_odds","scope_type":"match",
        "scope_id":"match-1","value":0.7}]
    result = validate(values)
    assert result["valid"] is True and result["rejected"][0]["reason"].startswith("in-play")

def test_wrong_scope_identity_does_not_satisfy_requirement():
    values = rows(); values[0]["scope_id"] = "another-team"
    result = validate(values)
    assert result["valid"] is False
    assert result["rejected"][0]["reason"] == "entity scope does not match target fixture"

def test_wrong_match_identity_does_not_satisfy_requirement():
    values = rows(); values[0]["target_match_id"] = "other-match"
    assert validate(values)["valid"] is False

def test_duplicate_feature_input_is_rejected():
    values = rows(); values.append(dict(values[0], observation_id="duplicate"))
    with pytest.raises(ValueError, match="duplicate market feature"):
        validate(values)

def test_invalid_values_and_negative_averages_are_rejected():
    values = rows(); values[0]["value"] = "1.2"
    with pytest.raises(ValueError, match="numeric"):
        validate(values)
    values = rows(); values[0]["value"] = -0.1
    with pytest.raises(ValueError, match="cannot be negative"):
        validate(values)

def test_planned_markets_have_no_enabled_feature_contract():
    with pytest.raises(ValueError, match="planned"):
        requirements_for_market("match_result_1x2")

def test_unknown_market_rejected_by_catalog():
    with pytest.raises(KeyError, match="Unknown market_id"):
        requirements_for_market("made_up_market")
