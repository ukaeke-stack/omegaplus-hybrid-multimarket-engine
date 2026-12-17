import sqlite3

import pytest

from omegaplus_engine.strategy.account_forecast_ledger import AccountScopedForecastLedger


def test_forecast_pages_are_isolated_by_account_and_stably_paginated():
    ledger = AccountScopedForecastLedger()
    for account, prefix in (("acct-a", "a"), ("acct-b", "b")):
        for index in range(3):
            ledger.record_published_forecast(
                account, "over_2_5", "champion", f"{prefix}-{index}",
                f"2026-12-17T10:0{index}:00Z",
                {"match_id": f"{prefix}-match-{index}", "market": "over_2_5"},
            )

    first = ledger.list_forecasts_page_for_account(
        "acct-a", "over_2_5", "champion", limit=2
    )
    assert [item["forecast_id"] for item in first["items"]] == ["a-0", "a-1"]
    assert first["has_more"] is True
    second = ledger.list_forecasts_page_for_account(
        "acct-a", "over_2_5", "champion", limit=2, cursor=first["next_cursor"]
    )
    assert [item["forecast_id"] for item in second["items"]] == ["a-2"]
    assert second["has_more"] is False

    other = ledger.list_forecasts_page_for_account(
        "acct-b", "over_2_5", "champion", limit=10
    )
    assert [item["forecast_id"] for item in other["items"]] == ["b-0", "b-1", "b-2"]
    with pytest.raises(ValueError, match="does not belong"):
        ledger.list_forecasts_page_for_account(
            "acct-b", "over_2_5", "champion", limit=2, cursor=first["next_cursor"]
        )


def test_account_scope_is_applied_even_when_forecast_ids_overlap():
    ledger = AccountScopedForecastLedger()
    for account, team in (("acct-a", "Alpha"), ("acct-b", "Beta")):
        ledger.record_published_forecast(
            account, "over_2_5", "champion", "same-id",
            "2026-12-17T10:00:00Z", {"home_team": team},
        )
    a = ledger.list_forecasts_page_for_account("acct-a", "over_2_5", "champion")
    b = ledger.list_forecasts_page_for_account("acct-b", "over_2_5", "champion")
    assert a["items"][0]["home_team"] == "Alpha"
    assert b["items"][0]["home_team"] == "Beta"


def test_publication_is_idempotent_but_conflicting_reuse_is_rejected():
    ledger = AccountScopedForecastLedger()
    args = ("acct-a", "over_2_5", "champion", "f-1", "2026-12-17T10:00:00Z")
    payload = {"match_id": "match-1"}
    assert ledger.record_published_forecast(*args, payload)["status"] == "forecast_recorded"
    assert ledger.record_published_forecast(*args, payload)["status"] == "existing_forecast_reused"
    with pytest.raises(ValueError, match="conflicting"):
        ledger.record_published_forecast(*args, {"match_id": "tampered"})


def test_published_forecasts_cannot_be_updated_or_deleted():
    ledger = AccountScopedForecastLedger()
    ledger.record_published_forecast(
        "acct-a", "over_2_5", "champion", "f-1",
        "2026-12-17T10:00:00Z", {"match_id": "match-1"},
    )
    with pytest.raises(sqlite3.IntegrityError, match="immutable"):
        ledger._db.execute(
            "UPDATE published_forecasts SET payload_json = '{}' WHERE forecast_id = 'f-1'"
        )
    with pytest.raises(sqlite3.IntegrityError, match="immutable"):
        ledger._db.execute("DELETE FROM published_forecasts WHERE forecast_id = 'f-1'")


@pytest.mark.parametrize("limit", [0, -1, 101, True, 1.5, "10"])
def test_page_limit_validation(limit):
    ledger = AccountScopedForecastLedger()
    with pytest.raises(ValueError, match="limit"):
        ledger.list_forecasts_page_for_account(
            "acct-a", "over_2_5", "champion", limit=limit
        )


def test_malformed_cursor_is_rejected():
    ledger = AccountScopedForecastLedger()
    with pytest.raises(ValueError, match="cursor"):
        ledger.list_forecasts_page_for_account(
            "acct-a", "over_2_5", "champion", cursor="not-a-valid-cursor"
        )


def test_reviewed_fixture_bindings_are_append_only():
    ledger = AccountScopedForecastLedger()
    ledger.record_published_forecast(
        "acct-a", "over_2_5", "champion", "f-1",
        "2026-12-17T08:00:00Z", {"match_id": "match-1"},
    )
    ledger.record_fixture_binding(
        "acct-a", "f-1", canonical_match_id="match-1",
        competition="League One", home_team="Alpha", away_team="Beta",
        kickoff_utc="2026-12-17T09:00:00Z", mapping_provenance="reviewed",
        reviewed_by="reviewer", bound_at_utc="2026-12-17T08:01:00Z",
    )
    with pytest.raises(sqlite3.IntegrityError, match="immutable"):
        ledger._db.execute(
            "UPDATE fixture_bindings SET canonical_match_id='tampered' WHERE account_id='acct-a'"
        )
    with pytest.raises(sqlite3.IntegrityError, match="immutable"):
        ledger._db.execute("DELETE FROM fixture_bindings WHERE account_id='acct-a'")
    ledger.close()


def test_fixture_binding_rejects_naive_timestamps_and_cross_account_forecast():
    ledger = AccountScopedForecastLedger()
    ledger.record_published_forecast(
        "acct-a", "over_2_5", "champion", "f-1",
        "2026-12-17T08:00:00Z", {"match_id": "match-1"},
    )
    args = dict(
        canonical_match_id="match-1", competition="League One",
        home_team="Alpha", away_team="Beta", kickoff_utc="2026-12-17T09:00:00",
        mapping_provenance="reviewed", reviewed_by="reviewer",
        bound_at_utc="2026-12-17T08:01:00Z",
    )
    with pytest.raises(ValueError, match="timezone-aware"):
        ledger.record_fixture_binding("acct-a", "f-1", **args)
    with pytest.raises(ValueError, match="does not belong"):
        ledger.record_fixture_binding(
            "acct-b", "f-1", **{**args, "kickoff_utc": "2026-12-17T09:00:00Z"}
        )
    ledger.close()
