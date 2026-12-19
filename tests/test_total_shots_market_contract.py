from omegaplus_engine.markets.catalog import get_market, list_markets


def test_total_shots_markets_are_dormant_planned_contracts() -> None:
    total_shots = get_market("total_shots_over_under")
    shots_on_target = get_market("total_shots_on_target_over_under")

    assert total_shots.status == "planned"
    assert shots_on_target.status == "planned"
    assert total_shots.probability_kind == "binary"
    assert shots_on_target.probability_kind == "binary"
    assert total_shots.outcomes == ("over", "under")
    assert shots_on_target.outcomes == ("over", "under")
    assert total_shots.family == "shots_total"
    assert shots_on_target.family == "shots_on_target"


def test_total_shots_markets_are_not_research_or_live_enabled() -> None:
    research_ids = {market.market_id for market in list_markets(status="research")}
    planned_ids = {market.market_id for market in list_markets(status="planned")}

    assert "total_shots_over_under" not in research_ids
    assert "total_shots_on_target_over_under" not in research_ids
    assert "total_shots_over_under" in planned_ids
    assert "total_shots_on_target_over_under" in planned_ids


def test_shots_settlement_contracts_require_provider_semantics() -> None:
    total_shots = get_market("total_shots_over_under")
    shots_on_target = get_market("total_shots_on_target_over_under")

    assert "selected event-data provider" in total_shots.settlement_basis
    assert "provider" in shots_on_target.settlement_basis
    assert "blocked shots" in shots_on_target.description
    assert "no prediction" in total_shots.description
    assert "no prediction" in shots_on_target.description
