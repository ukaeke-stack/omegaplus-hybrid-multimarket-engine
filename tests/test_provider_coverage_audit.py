from datetime import date

import pytest

from omegaplus_engine.data.provider_coverage_audit import (
    audit_league_season_payload,
    summarize_coverage,
)


def payload():
    return {
        "response": [{
            "league": {"id": 999, "name": "NPFL"},
            "country": {"name": "Nigeria"},
            "seasons": [
                {"year": 2024, "coverage": {
                    "fixtures": {"events": True, "lineups": False,
                                 "statistics_fixtures": False, "statistics_players": False},
                    "standings": True, "players": True, "top_scorers": True,
                    "injuries": False, "predictions": False, "odds": False,
                }},
                {"year": 2025, "coverage": {
                    "fixtures": {"events": True, "lineups": None},
                    "standings": True,
                }},
            ],
        }]
    }


def test_audits_each_competition_season_and_preserves_unknown_flags():
    rows = audit_league_season_payload(
        payload(), provider_id="api_football", checked_at=date(2026, 12, 18)
    )
    assert len(rows) == 2
    assert rows[0].competition_name == "NPFL"
    assert rows[0].country == "Nigeria"
    assert rows[0].flags["events"] is True
    assert rows[0].flags["odds"] is False
    assert rows[1].flags["lineups"] is None
    assert rows[1].flags["odds"] is None


def test_summary_does_not_treat_unknown_as_supported_and_marks_stale():
    rows = audit_league_season_payload(
        payload(), provider_id="api_football", checked_at=date(2026, 10, 1)
    )
    summary = summarize_coverage(rows, as_of=date(2026, 12, 18), max_age_days=30)
    assert summary["fresh_seasons"] == 0
    assert summary["stale_or_future_seasons"] == 2
    assert summary["features"]["odds"]["supported"] == 0


def test_summary_counts_true_false_and_unknown_separately():
    rows = audit_league_season_payload(
        payload(), provider_id="api_football", checked_at=date(2026, 12, 18)
    )
    summary = summarize_coverage(rows, as_of=date(2026, 12, 18))
    assert summary["features"]["events"]["supported"] == 2
    assert summary["features"]["lineups"]["unsupported"] == 1
    assert summary["features"]["lineups"]["unknown"] == 1


def test_rejects_malformed_payload():
    with pytest.raises(ValueError, match="response array"):
        audit_league_season_payload({}, provider_id="x", checked_at=date.today())


def test_rejects_invalid_coverage_flag():
    bad = payload()
    bad["response"][0]["seasons"][0]["coverage"]["odds"] = "yes"
    with pytest.raises(ValueError, match="invalid provider coverage"):
        audit_league_season_payload(
            bad, provider_id="api_football", checked_at=date.today()
        )


def test_rejects_future_evidence_as_fresh():
    rows = audit_league_season_payload(
        payload(), provider_id="api_football", checked_at=date(2026, 12, 19)
    )
    summary = summarize_coverage(rows, as_of=date(2026, 12, 18))
    assert summary["fresh_seasons"] == 0
    assert summary["stale_or_future_seasons"] == 2
