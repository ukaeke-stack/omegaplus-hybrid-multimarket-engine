from omegaplus_engine.data.competition_catalog import (
    Competition,
    coverage_report,
    discover_competitions,
)


def league_row(league_id, name, country, years=(2024, 2025)):
    return {
        "league": {"id": league_id, "name": name, "type": "League"},
        "country": {"name": country, "code": "NG" if country == "Nigeria" else None},
        "seasons": [
            {"year": year, "current": year == max(years)}
            for year in years
        ],
    }


def test_discovery_paginates_and_applies_filters():
    calls = []

    class Client:
        def _get_json(self, path, params):
            calls.append((path, params))
            page = params["page"]
            return {
                "response": [league_row(page, f"Competition {page}", "Nigeria")],
                "paging": {"current": page, "total": 2},
            }

    rows = discover_competitions(Client(), country="Nigeria", season=2025)
    assert len(rows) == 2
    assert calls[0] == ("leagues", {"country": "Nigeria", "season": 2025, "page": 1})
    assert rows[0].current_season == 2025
    assert rows[0].seasons == (2024, 2025)


def test_coverage_report_does_not_claim_subscription_entitlement():
    rows = [
        Competition(123, "Nigeria Professional Football League", "League", "Nigeria", "NG", (2025,), 2025),
        Competition(456, "CAF Champions League", "Cup", "Africa", None, (2025,), 2025),
        Competition(789, "Example League", "League", "Example", None, (2025,), 2025),
    ]
    report = coverage_report(rows)
    assert len(report["target_competitions_observed"]) == 2
    assert report["coverage_status"] == "observed_in_provider_catalogue"
    assert report["subscription_entitlement"] == "not_verified"


def test_empty_catalogue_reports_not_observed():
    report = coverage_report([])
    assert report["coverage_status"] == "not_observed"
    assert report["target_competitions_observed"] == []


def test_invalid_season_rejected():
    class Client:
        def _get_json(self, path, params):
            raise AssertionError("provider must not be called")

    import pytest
    with pytest.raises(ValueError):
        discover_competitions(Client(), season=True)


def test_malformed_competition_country_shape_fails_closed():
    from omegaplus_engine.data.api_football import ApiFootballError
    import pytest

    class Client:
        def _get_json(self, path, params):
            return {
                "response": [{
                    "league": {"id": 1, "name": "Example", "type": "League"},
                    "country": ["not", "an", "object"],
                    "seasons": [],
                }],
                "paging": {"total": 1},
            }

    with pytest.raises(ApiFootballError, match="malformed competition"):
        discover_competitions(Client())


def test_malformed_pagination_shape_fails_closed():
    from omegaplus_engine.data.api_football import ApiFootballError
    import pytest

    class Client:
        def _get_json(self, path, params):
            return {"response": [], "paging": ["invalid"]}

    with pytest.raises(ApiFootballError, match="pagination"):
        discover_competitions(Client())


def test_boolean_pagination_total_is_rejected():
    from omegaplus_engine.data.api_football import ApiFootballError
    import pytest

    class Client:
        def _get_json(self, path, params):
            return {"response": [], "paging": {"total": True}}

    with pytest.raises(ApiFootballError, match="pagination"):
        discover_competitions(Client())
