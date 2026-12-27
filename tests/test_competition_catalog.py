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


def test_historical_season_audit_reports_missing_years():
    from omegaplus_engine.data.competition_catalog import audit_historical_season_coverage

    rows = [
        Competition(111, "Nigeria Premier League", "League", "Nigeria", "NG", (2023, 2025), 2025)
    ]
    report = audit_historical_season_coverage(
        rows, country="Nigeria", name_terms=("Premier League",),
        required_seasons=(2023, 2024, 2025),
    )
    assert report["coverage_status"] == "incomplete"
    assert report["matches"][0]["missing_required_seasons"] == [2024]
    assert report["subscription_entitlement"] == "not_verified"


def test_historical_season_audit_does_not_guess_ambiguous_competition():
    from omegaplus_engine.data.competition_catalog import audit_historical_season_coverage

    rows = [
        Competition(111, "Premier League", "League", "Nigeria", "NG", (2025,), 2025),
        Competition(222, "Premier League Women", "League", "Nigeria", "NG", (2025,), 2025),
    ]
    report = audit_historical_season_coverage(
        rows, country="Nigeria", name_terms=("Premier League",),
        required_seasons=(2025,),
    )
    assert report["coverage_status"] == "ambiguous"
    assert report["candidate_count"] == 2


def test_historical_season_audit_reports_not_observed():
    from omegaplus_engine.data.competition_catalog import audit_historical_season_coverage

    report = audit_historical_season_coverage(
        [], country="Nigeria", name_terms=("NPFL",), required_seasons=(2024, 2025)
    )
    assert report["coverage_status"] == "not_observed"
    assert report["matches"] == []


def test_historical_season_audit_validates_required_years():
    from omegaplus_engine.data.competition_catalog import audit_historical_season_coverage
    import pytest

    with pytest.raises(ValueError):
        audit_historical_season_coverage([], required_seasons=(2025, True))


def test_cli_can_emit_historical_season_audit(monkeypatch, capsys, tmp_path):
    import json
    from omegaplus_engine.data import competition_cli

    sample = Competition(55, "Nigeria Premier League", "League", "Nigeria", "NG", (2024, 2025), 2025)
    monkeypatch.setattr(competition_cli, "ApiFootballClient", lambda: object())
    monkeypatch.setattr(competition_cli, "discover_competitions", lambda *a, **k: [sample])
    authorization_file = tmp_path / "rights.json"
    authorization_file.write_text(json.dumps({
        "source_name": "api-football",
        "approval_reference": "synthetic-test-approval",
        "rights_review_reference": "synthetic-test-review",
        "terms_version": "synthetic-test-terms",
        "effective_from_utc": "2026-12-01T00:00:00Z",
        "effective_until_utc": "2027-12-01T00:00:00Z",
        "approved_competitions": ["*"],
        "permitted_purposes": ["collection"],
        "reviewer_id": "test-reviewer",
        "reviewed_at_utc": "2026-11-30T00:00:00Z",
    }), encoding="utf-8")
    result = competition_cli.main([
        "--authorization-file", str(authorization_file),
        "--country", "Nigeria",
        "--required-seasons", "2023,2024,2025",
        "--target-country", "Nigeria",
        "--target-name-term", "Premier League",
    ])
    payload = json.loads(capsys.readouterr().out)
    assert result == 0
    assert payload["historical_season_audit"]["coverage_status"] == "incomplete"
    assert payload["historical_season_audit"]["matches"][0]["missing_required_seasons"] == [2023]


def test_discovery_preserves_per_season_statistics_and_odds_coverage():
    class Client:
        def _get_json(self, path, params):
            return {
                "response": [{
                    "league": {"id": 39, "name": "Example League", "type": "League"},
                    "country": {"name": "Example", "code": "EX"},
                    "seasons": [
                        {
                            "year": 2024, "current": False,
                            "coverage": {
                                "fixtures": {"statistics_fixtures": True, "events": True},
                                "odds": False,
                            },
                        },
                        {
                            "year": 2025, "current": True,
                            "coverage": {
                                "fixtures": {"statistics_fixtures": False, "events": True},
                                "odds": True,
                            },
                        },
                    ],
                }],
                "paging": {"total": 1},
            }

    rows = discover_competitions(Client())
    assert rows[0].season_coverage[0].season == 2024
    assert rows[0].season_coverage[0].fixture_statistics is True
    assert rows[0].season_coverage[1].fixture_statistics is False
    report = coverage_report(rows, target_countries=("Example",), target_terms=())
    assert report["target_competitions_observed"][0]["season_coverage"][1] == {
        "season": 2025,
        "fixture_statistics": False,
        "fixture_events": True,
        "odds": True,
    }


def test_discovery_rejects_malformed_season_coverage_flags():
    from omegaplus_engine.data.api_football import ApiFootballError
    import pytest

    class Client:
        def _get_json(self, path, params):
            return {
                "response": [{
                    "league": {"id": 39, "name": "Example League", "type": "League"},
                    "country": {"name": "Example"},
                    "seasons": [{
                        "year": 2025,
                        "coverage": {"fixtures": {"statistics_fixtures": "yes"}},
                    }],
                }],
                "paging": {"total": 1},
            }

    with pytest.raises(ApiFootballError, match="coverage flag"):
        discover_competitions(Client())
