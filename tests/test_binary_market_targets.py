import pytest

from omegaplus_engine.models.binary_market_targets import derive_binary_market_outcome


@pytest.mark.parametrize(
    ("market_id", "home", "away", "expected"),
    [
        ("over_0_5", 0, 0, False),
        ("over_0_5", 1, 0, True),
        ("over_1_5", 1, 1, True),
        ("over_2_5", 1, 1, False),
        ("over_2_5", 2, 1, True),
        ("over_3_5", 2, 2, True),
        ("over_4_5", 2, 2, False),
        ("both_teams_to_score", 1, 0, False),
        ("both_teams_to_score", 1, 1, True),
        ("home_team_over_0_5", 1, 0, True),
        ("away_team_over_0_5", 1, 0, False),
    ],
)
def test_catalog_binary_goal_markets_map_to_score_targets(market_id, home, away, expected):
    assert derive_binary_market_outcome(market_id, home, away) is expected


def test_non_binary_catalog_market_is_rejected():
    with pytest.raises(ValueError, match="not a binary market"):
        derive_binary_market_outcome("match_result_1x2", 2, 1)


@pytest.mark.parametrize(
    "market_id",
    [
        "total_shots_over_under",
        "total_shots_on_target_over_under",
        "total_corners_9_5",
        "total_cards_4_5",
    ],
)
def test_markets_without_score_only_settlement_fail_closed(market_id):
    with pytest.raises(ValueError, match="full-time score is insufficient"):
        derive_binary_market_outcome(market_id, 2, 1)


def test_half_time_market_is_rejected_as_non_binary():
    with pytest.raises(ValueError, match="not a binary market"):
        derive_binary_market_outcome("half_time_result", 2, 1)


@pytest.mark.parametrize(("home", "away"), [(True, 0), (1, -1), (1.5, 0)])
def test_invalid_final_scores_are_rejected(home, away):
    with pytest.raises(ValueError):
        derive_binary_market_outcome("over_2_5", home, away)
