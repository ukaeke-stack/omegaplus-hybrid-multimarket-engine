from decimal import Decimal

import pytest

from omegaplus_engine.sports.market_binding import (
    SportMarketBinding,
    bind_sport_market,
)


def test_football_over_25_is_research_enabled_only_through_exact_binding() -> None:
    binding = bind_sport_market(
        "football", "goals_total", market_id="over_2_5"
    )
    assert binding.status == "research"
    assert binding.forecast_enabled is True


def test_planned_football_market_remains_disabled() -> None:
    binding = bind_sport_market(
        "football", "result", market_id="match_result_1x2"
    )
    assert binding.status == "planned"
    assert binding.forecast_enabled is False


@pytest.mark.parametrize(
    ("sport_id", "family"),
    [
        ("basketball", "total_points"),
        ("tennis", "total_games"),
        ("baseball", "total_runs"),
        ("cricket", "innings_total"),
        ("ice_hockey", "total_goals"),
        ("american_football", "total_points"),
    ],
)
def test_future_sport_families_can_be_declared_but_not_activated(
    sport_id: str, family: str
) -> None:
    binding = bind_sport_market(sport_id, family)
    assert binding.status == "planned"
    assert binding.forecast_enabled is False


def test_market_family_must_belong_to_the_selected_sport() -> None:
    with pytest.raises(ValueError, match="not supported by sport"):
        bind_sport_market("basketball", "goals_total")


def test_exact_market_id_must_match_the_selected_family() -> None:
    with pytest.raises(ValueError, match="belongs to family"):
        bind_sport_market(
            "football", "result", market_id="over_2_5"
        )


def test_non_football_sports_cannot_reuse_football_market_ids() -> None:
    with pytest.raises(ValueError, match="only in the football"):
        bind_sport_market(
            "basketball", "total_points", market_id="over_2_5"
        )


def test_shots_contract_requires_offer_level_numeric_line() -> None:
    with pytest.raises(ValueError, match="requires an explicit offer line"):
        bind_sport_market("football", "shots_total")
    binding = bind_sport_market(
        "football", "shots_total", line=Decimal("23.5")
    )
    assert binding.line == Decimal("23.5")
    assert binding.status == "planned"


@pytest.mark.parametrize("line", [float(23.5), True, "NaN", "Infinity", "not-a-line"])
def test_invalid_shots_line_is_rejected(line: object) -> None:
    with pytest.raises(ValueError):
        SportMarketBinding("football", "shots_total", line=line)  # type: ignore[arg-type]


def test_non_line_market_rejects_unexpected_line() -> None:
    with pytest.raises(ValueError, match="does not accept a line"):
        bind_sport_market("football", "goals_total", market_id="over_2_5", line="2.5")
