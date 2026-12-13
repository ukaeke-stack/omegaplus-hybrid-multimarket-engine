from datetime import datetime
import pytest
from omegaplus_engine.data.fixture_coverage_audit import (
    ExpectedCompetitionSeason, FixtureMarketObservation, audit_fixture_market_coverage,
)

def inventory():
    return ExpectedCompetitionSeason("league-1", "2025-26", ("fx-1", "fx-2", "fx-3"))

def observation(source, provider_id, canonical_id, *, result=False, markets=(), resolved=True, conflict=False):
    return FixtureMarketObservation(source, "league-1", "2025-26", provider_id, canonical_id,
                                    result, frozenset(markets), resolved, conflict)

def test_audit_reports_missing_results_markets_unresolved_and_conflicts():
    rows = [
        observation("provider-a", "a1", "fx-1", result=True, markets=("1x2", "over_under_2_5")),
        observation("provider-b", "b1", "fx-1", markets=("corners",), conflict=True),
        observation("provider-a", "a2", "fx-2", markets=("1x2",)),
        observation("provider-a", "a3", None, resolved=False),
        observation("provider-a", "a4", "outside-inventory", result=True),
    ]
    report, = audit_fixture_market_coverage([inventory()], rows, required_markets=("1x2", "over_under_2_5", "corners"))
    assert (report.expected_fixtures, report.observed_fixtures) == (3, 2)
    assert report.missing_fixture_ids == ("fx-3",)
    assert report.unexpected_fixture_ids == ("outside-inventory",)
    assert report.fixtures_with_final_result == 1
    assert report.fixtures_missing_final_result == ("fx-2", "fx-3")
    assert report.unresolved_identity_rows == 1
    assert report.conflict_fixture_ids == ("fx-1",)
    markets = {item.market: item for item in report.market_coverage}
    assert markets["1x2"].fixtures_with_data == 2
    assert markets["over_under_2_5"].fixtures_missing_data == ("fx-2", "fx-3")
    assert markets["corners"].fixtures_with_data == 0

def test_market_availability_is_unioned_without_double_counting_fixtures():
    rows = [observation("a", "a1", "fx-1", markets=("1x2",)),
            observation("b", "b1", "fx-1", markets=("corners",))]
    report, = audit_fixture_market_coverage([inventory()], rows, required_markets=("1x2", "corners"))
    assert report.observed_fixtures == 1
    assert {m.market: m.fixtures_with_data for m in report.market_coverage} == {"1x2": 1, "corners": 1}

def test_duplicate_provider_observation_is_rejected():
    row = observation("a", "a1", "fx-1")
    with pytest.raises(ValueError, match="duplicate provider fixture"):
        audit_fixture_market_coverage([inventory()], [row, row], required_markets=("1x2",))

def test_observation_requires_reviewed_inventory():
    with pytest.raises(ValueError, match="no reviewed inventory"):
        audit_fixture_market_coverage([inventory()], [observation("a", "a1", "fx-1",)], required_markets=("1x2",))

def test_unresolved_identity_cannot_claim_canonical_fixture_id():
    with pytest.raises(ValueError, match="must not claim"):
        observation("a", "a1", "fx-1", resolved=False)

def test_duplicate_inventory_and_empty_market_list_are_rejected():
    with pytest.raises(ValueError, match="duplicate expected"):
        audit_fixture_market_coverage([inventory(), inventory()], [], required_markets=("1x2",))
    with pytest.raises(ValueError, match="required_markets"):
        audit_fixture_market_coverage([inventory()], [], required_markets=())

def test_inventory_requires_unique_fixture_ids():
    with pytest.raises(ValueError, match="must be unique"):
        ExpectedCompetitionSeason("league-1", "2025-26", ("fx-1", "fx-1"))