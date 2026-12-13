from dataclasses import FrozenInstanceError

import pytest

from omegaplus_engine.markets.catalog import MarketDefinition, get_market, list_markets


def test_correct_score_catalogue_outcomes_are_immutable_and_exhaustive():
    market = get_market("correct_score")
    assert isinstance(market.outcomes, tuple)
    assert len(market.outcomes) == 26
    assert market.outcomes[-1] == "other"
    with pytest.raises(FrozenInstanceError):
        market.outcomes = ("0-0", "other")


@pytest.mark.parametrize(
    "changes, message",
    [
        ({"market_id": ""}, "market_id"),
        ({"label": " "}, "label"),
        ({"family": ""}, "family"),
        ({"settlement_basis": ""}, "settlement_basis"),
        ({"description": ""}, "description"),
        ({"outcomes": ["yes", "no"]}, "immutable tuple"),
        ({"outcomes": ("yes", "")}, "non-empty strings"),
        ({"outcomes": ("yes", "yes")}, "unique values"),
    ],
)
def test_market_definition_rejects_invalid_contracts(changes, message):
    values = dict(
        market_id="test_market",
        label="Test market",
        family="test",
        outcomes=("yes", "no"),
        probability_kind="binary",
        status="research",
        settlement_basis="Regulation time",
        description="Test contract",
    )
    values.update(changes)
    with pytest.raises(ValueError, match=message):
        MarketDefinition(**values)


def test_catalogue_market_ids_are_unique():
    markets = list_markets()
    ids = [market.market_id for market in markets]
    assert len(ids) == len(set(ids))


@pytest.mark.parametrize(
    "changes, message",
    [
        ({"market_id": "Over 2.5"}, "lowercase snake_case"),
        ({"market_id": "2_over"}, "lowercase snake_case"),
        ({"probability_kind": None}, "unsupported probability_kind"),
        ({"probability_kind": []}, "unsupported probability_kind"),
        ({"status": None}, "market status"),
        ({"status": []}, "market status"),
    ],
)
def test_market_definition_rejects_invalid_identifier_and_enum_types(changes, message):
    values = dict(
        market_id="test_market",
        label="Test market",
        family="test",
        outcomes=("yes", "no"),
        probability_kind="binary",
        status="research",
        settlement_basis="Regulation time",
        description="Test contract",
    )
    values.update(changes)
    with pytest.raises(ValueError, match=message):
        MarketDefinition(**values)
