import pytest

from omegaplus_engine.markets.score_targets import (
    ScoreMarketContract,
    derive_score_market_target,
    derive_score_market_targets,
)


@pytest.mark.parametrize(
    ("selection", "score", "expected"),
    [
        ("over", (2, 1), True),
        ("over", (1, 1), False),
        ("under", (1, 1), True),
        ("under", (2, 1), False),
    ],
)
def test_total_goals_half_line_targets(selection, score, expected):
    result = derive_score_market_target(
        ScoreMarketContract("total_goals_over_under", selection, line="2.5"),
        home_goals=score[0], away_goals=score[1],
    )
    assert result.target is expected


@pytest.mark.parametrize(
    ("selection", "score", "expected"),
    [
        ("yes", (1, 1), True),
        ("yes", (2, 0), False),
        ("no", (2, 0), True),
        ("no", (1, 1), False),
    ],
)
def test_btts_targets(selection, score, expected):
    result = derive_score_market_target(
        ScoreMarketContract("both_teams_to_score", selection),
        home_goals=score[0], away_goals=score[1],
    )
    assert result.target is expected


@pytest.mark.parametrize(
    ("family", "selection", "score", "expected"),
    [
        ("match_result", "home", (2, 0), True),
        ("match_result", "draw", (1, 1), True),
        ("match_result", "away", (0, 2), True),
        ("double_chance", "home_or_draw", (1, 1), True),
        ("double_chance", "away_or_draw", (0, 1), True),
        ("double_chance", "home_or_away", (2, 0), True),
        ("double_chance", "home_or_away", (1, 1), False),
    ],
)
def test_result_and_double_chance_targets(family, selection, score, expected):
    result = derive_score_market_target(
        ScoreMarketContract(family, selection),
        home_goals=score[0], away_goals=score[1],
    )
    assert result.target is expected


@pytest.mark.parametrize("line", ["2", "2.25", "2.75", "NaN", "Infinity", "-0.5", "bad"])
def test_rejects_unsupported_total_goals_lines(line):
    with pytest.raises(ValueError, match="half-goal"):
        derive_score_market_target(
            ScoreMarketContract("total_goals_over_under", "over", line=line),
            home_goals=2, away_goals=1,
        )


@pytest.mark.parametrize("bad_score", [True, -1, 1.5, "2"])
def test_rejects_invalid_scores(bad_score):
    with pytest.raises(ValueError, match="non-negative integer"):
        derive_score_market_target(
            ScoreMarketContract("match_result", "home"),
            home_goals=bad_score, away_goals=0,
        )


def test_rejects_wrong_period_scope_and_settlement_semantics():
    for contract in (
        ScoreMarketContract("match_result", "home", period="first_half"),
        ScoreMarketContract("match_result", "home", event_scope="team"),
        ScoreMarketContract("match_result", "home", settlement_rules="includes_extra_time"),
    ):
        with pytest.raises(ValueError, match="unsupported"):
            derive_score_market_target(contract, home_goals=1, away_goals=0)


def test_rejects_unknown_market_family_instead_of_guessing():
    with pytest.raises(ValueError, match="not supported"):
        derive_score_market_target(
            ScoreMarketContract("total_shots", "over", line="20.5"),
            home_goals=1, away_goals=0,
        )


def test_target_is_outcome_label_and_preserves_contract():
    contract = ScoreMarketContract("total_goals_over_under", "over", line="2.5")
    result = derive_score_market_target(contract, home_goals=2, away_goals=1)
    assert result.contract == contract
    assert result.target is True
    assert (result.home_goals, result.away_goals) == (2, 1)


def test_multiple_market_labels_are_separate_and_keyed_by_fixture():
    from types import SimpleNamespace

    examples = [
        SimpleNamespace(match_id="fixture-1", home_goals=2, away_goals=1),
        SimpleNamespace(match_id="fixture-2", home_goals=1, away_goals=0),
    ]
    contracts = (
        ScoreMarketContract("total_goals_over_under", "over", line="2.5"),
        ScoreMarketContract("both_teams_to_score", "yes"),
        ScoreMarketContract("match_result", "home"),
    )
    labels = derive_score_market_targets(examples, contracts=contracts)
    assert [(item.match_id, item.target) for item in labels] == [
        ("fixture-1", True), ("fixture-1", True), ("fixture-1", True),
        ("fixture-2", False), ("fixture-2", False), ("fixture-2", True),
    ]
    assert len(labels) == len(examples) * len(contracts)
    assert examples[0].home_goals == 2


def test_multi_market_label_builder_rejects_duplicate_fixtures():
    from types import SimpleNamespace

    example = SimpleNamespace(match_id="same", home_goals=1, away_goals=0)
    with pytest.raises(ValueError, match="duplicate fixture id"):
        derive_score_market_targets(
            [example, example],
            contracts=(ScoreMarketContract("match_result", "home"),),
        )


def test_multi_market_label_builder_rejects_missing_score_fields():
    from types import SimpleNamespace

    with pytest.raises(ValueError, match="missing fixture identity or final scores"):
        derive_score_market_targets(
            [SimpleNamespace(match_id="fixture-1")],
            contracts=(ScoreMarketContract("match_result", "home"),),
        )
