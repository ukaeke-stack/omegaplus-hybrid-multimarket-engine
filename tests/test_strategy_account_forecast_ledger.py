import sqlite3

import pytest

from omegaplus_engine.strategy.account_forecast_ledger import AccountScopedForecastLedger


def _publish(ledger, account, forecast_id):
    return ledger.record_published_forecast(
        account, "over_2_5", "champion", forecast_id,
        "2026-12-17T10:00:00Z", {"match_id": forecast_id},
    )


def _settle(ledger, account, forecast_id, settlement_id, home=2, away=1, source="official-feed"):
    return ledger.record_verified_settlement(
        account, forecast_id, settlement_id, home_goals=home, away_goals=away,
        source_provenance=source, settled_at_utc="2026-12-17T12:00:00Z",
        retrieved_at_utc="2026-12-17T12:01:00Z",
    )


def test_forecast_pages_are_isolated_by_account_and_stably_paginated():
    ledger = AccountScopedForecastLedger()
    for account, prefix in (("acct-a", "a"), ("acct-b", "b")):
        for index in range(3):
            ledger.record_published_forecast(
                account, "over_2_5", "champion", f"{prefix}-{index}",
                f"2026-12-17T10:0{index}:00Z",
                {"match_id": f"{prefix}-match-{index}", "market": "over_2_5"},
            )
    first = ledger.list_forecasts_page_for_account("acct-a", "over_2_5", "champion", limit=2)
    assert [item["forecast_id"] for item in first["items"]] == ["a-0", "a-1"]
    assert first["has_more"] is True
    second = ledger.list_forecasts_page_for_account(
        "acct-a", "over_2_5", "champion", limit=2, cursor=first["next_cursor"]
    )
    assert [item["forecast_id"] for item in second["items"]] == ["a-2"]
    assert second["has_more"] is False
    other = ledger.list_forecasts_page_for_account("acct-b", "over_2_5", "champion", limit=10)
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
    _publish(ledger, "acct-a", "f-1")
    assert _publish(ledger, "acct-a", "f-1")["status"] == "existing_forecast_reused"
    with pytest.raises(ValueError, match="conflicting"):
        ledger.record_published_forecast(
            "acct-a", "over_2_5", "champion", "f-1",
            "2026-12-17T10:00:00Z", {"match_id": "tampered"},
        )


def test_forecasts_are_immutable():
    ledger = AccountScopedForecastLedger()
    _publish(ledger, "acct-a", "f-1")
    with pytest.raises(sqlite3.IntegrityError, match="immutable"):
        ledger._db.execute("UPDATE published_forecasts SET payload_json = '{}' WHERE forecast_id = 'f-1'")
    with pytest.raises(sqlite3.IntegrityError, match="immutable"):
        ledger._db.execute("DELETE FROM published_forecasts WHERE forecast_id = 'f-1'")


@pytest.mark.parametrize("limit", [0, -1, 101, True, 1.5, "10"])
def test_page_limit_validation(limit):
    ledger = AccountScopedForecastLedger()
    with pytest.raises(ValueError, match="limit"):
        ledger.list_forecasts_page_for_account("acct-a", "over_2_5", "champion", limit=limit)


def test_malformed_cursor_is_rejected():
    ledger = AccountScopedForecastLedger()
    with pytest.raises(ValueError, match="cursor"):
        ledger.list_forecasts_page_for_account(
            "acct-a", "over_2_5", "champion", cursor="not-a-valid-cursor"
        )


def test_settlement_requires_forecast_owned_by_same_account():
    ledger = AccountScopedForecastLedger()
    _publish(ledger, "acct-a", "forecast-a")
    with pytest.raises(KeyError, match="this account"):
        _settle(ledger, "acct-b", "forecast-a", "settle-b")


def test_settlement_computes_over_2_5_outcome_and_lists_only_account_rows():
    ledger = AccountScopedForecastLedger()
    _publish(ledger, "acct-a", "a-1")
    _publish(ledger, "acct-b", "b-1")
    assert _settle(ledger, "acct-a", "a-1", "s-a")["status"] == "settlement_recorded"
    assert _settle(ledger, "acct-b", "b-1", "s-b", home=1, away=1)["status"] == "settlement_recorded"
    a = ledger.list_verified_settlements_for_account("acct-a", "over_2_5", "champion")
    b = ledger.list_verified_settlements_for_account("acct-b", "over_2_5", "champion")
    assert [(row["forecast_id"], row["outcome"]) for row in a] == [("a-1", 1)]
    assert [(row["forecast_id"], row["outcome"]) for row in b] == [("b-1", 0)]


def test_settlement_is_idempotent_and_conflicting_replay_is_rejected():
    ledger = AccountScopedForecastLedger()
    _publish(ledger, "acct-a", "a-1")
    assert _settle(ledger, "acct-a", "a-1", "s-a")["status"] == "settlement_recorded"
    assert _settle(ledger, "acct-a", "a-1", "s-a")["status"] == "existing_settlement_reused"
    with pytest.raises(ValueError, match="conflicting settlement"):
        _settle(ledger, "acct-a", "a-1", "s-a", home=0, away=0)


def test_settlement_audit_is_immutable():
    ledger = AccountScopedForecastLedger()
    _publish(ledger, "acct-a", "a-1")
    _settle(ledger, "acct-a", "a-1", "s-a")
    with pytest.raises(sqlite3.IntegrityError, match="immutable"):
        ledger._db.execute("UPDATE verified_settlement_audit SET outcome = 0 WHERE settlement_id = 's-a'")
    with pytest.raises(sqlite3.IntegrityError, match="immutable"):
        ledger._db.execute("DELETE FROM verified_settlement_audit WHERE settlement_id = 's-a'")


@pytest.mark.parametrize("kwargs", [
    {"home_goals": -1, "away_goals": 0},
    {"home_goals": True, "away_goals": 0},
    {"home_goals": 1.5, "away_goals": 0},
])
def test_invalid_full_time_scores_are_rejected(kwargs):
    ledger = AccountScopedForecastLedger()
    _publish(ledger, "acct-a", "a-1")
    with pytest.raises(ValueError, match="non-negative integers"):
        ledger.record_verified_settlement(
            "acct-a", "a-1", "s-a", source_provenance="official-feed",
            settled_at_utc="2026-12-17T12:00:00Z",
            retrieved_at_utc="2026-12-17T12:01:00Z", **kwargs,
        )


def test_settlement_retrieval_cannot_precede_settlement():
    ledger = AccountScopedForecastLedger()
    _publish(ledger, "acct-a", "a-1")
    with pytest.raises(ValueError, match="cannot precede"):
        ledger.record_verified_settlement(
            "acct-a", "a-1", "s-a", home_goals=2, away_goals=1,
            source_provenance="official-feed", settled_at_utc="2026-12-17T12:01:00Z",
            retrieved_at_utc="2026-12-17T12:00:00Z",
        )
