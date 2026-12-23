import pytest

from omegaplus_engine.markets.compatibility import (
    require_research_eligible_market,
    resolve_sport_market,
)


def test_football_over25_is_compatible_but_not_live_approved():
    capability = require_research_eligible_market("football", "over_2_5")
    assert capability.family_compatible
    assert capability.research_eligible
    assert not capability.live_serving_approved


def test_basketball_cannot_use_football_over25_market():
    with pytest.raises(ValueError, match="not supported by sport"):
        resolve_sport_market("basketball", "over_2_5")


def test_planned_football_market_is_not_research_eligible():
    capability = resolve_sport_market("football", "over_1_5")
    assert capability.family_compatible
    assert not capability.research_eligible
    with pytest.raises(ValueError, match="not research-eligible"):
        require_research_eligible_market("football", "over_1_5")


def test_planned_sport_cannot_become_research_eligible_by_family_match():
    # Tennis and the existing handicap market share a family, but tennis is planned.
    capability = resolve_sport_market("tennis", "asian_handicap")
    assert capability.family_compatible
    assert not capability.research_eligible
    with pytest.raises(ValueError, match="not research-eligible"):
        require_research_eligible_market("tennis", "asian_handicap")


def test_unknown_sport_and_market_fail_closed():
    with pytest.raises(KeyError, match="Unknown sport_id"):
        resolve_sport_market("bad_sport", "over_2_5")
    with pytest.raises(KeyError, match="Unknown market_id"):
        resolve_sport_market("football", "not_a_market")

def test_every_catalogued_football_market_has_a_declared_football_family():
    from omegaplus_engine.markets.catalog import list_markets

    for market in list_markets():
        capability = resolve_sport_market("football", market.market_id)
        assert capability.family_compatible, market.market_id
