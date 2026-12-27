import pytest

from omegaplus_engine.sports.catalog import (
    SPORTS,
    SportDefinition,
    SportRegistry,
    get_sport,
    list_sports,
)


def test_football_is_the_only_research_sport_at_initial_rollout() -> None:
    assert [sport.sport_id for sport in list_sports(status="research")] == ["football"]
    assert get_sport("football").scoring_unit == "goals"


@pytest.mark.parametrize(
    ("sport_id", "scoring_unit", "periods"),
    [
        ("basketball", "points", 5),
        ("tennis", "games", 6),
        ("baseball", "runs", 10),
        ("cricket", "runs", 3),
        ("ice_hockey", "goals", 5),
        ("american_football", "points", 5),
    ],
)
def test_future_sports_have_distinct_event_structures(
    sport_id: str, scoring_unit: str, periods: int
) -> None:
    definition = get_sport(sport_id)
    assert definition.status == "planned"
    assert definition.scoring_unit == scoring_unit
    assert len(definition.periods) == periods


def test_unknown_sport_fails_closed() -> None:
    with pytest.raises(KeyError, match="Unknown sport_id"):
        get_sport("rugby_union")


def test_registry_rejects_duplicate_registration() -> None:
    definition = SportDefinition(
        "rugby_union", "Rugby union", "team", 2, "points",
        ("half_1", "half_2"), 2, "planned", ("match_winner",),
    )
    registry = SportRegistry((definition,))
    with pytest.raises(ValueError, match="already registered"):
        registry.register(definition)


@pytest.mark.parametrize(
    "changes",
    [
        {"sport_id": "Football"},
        {"participants_per_event": 1},
        {"regulation_periods": 3},
        {"status": "production"},
        {"market_families": ("winner", "winner")},
    ],
)
def test_invalid_sport_contract_is_rejected(changes: dict[str, object]) -> None:
    values: dict[str, object] = {
        "sport_id": "rugby_union",
        "label": "Rugby union",
        "participant_type": "team",
        "participants_per_event": 2,
        "scoring_unit": "points",
        "periods": ("half_1", "half_2"),
        "regulation_periods": 2,
        "status": "planned",
        "market_families": ("match_winner",),
    }
    values.update(changes)
    with pytest.raises(ValueError):
        SportDefinition(**values)  # type: ignore[arg-type]
