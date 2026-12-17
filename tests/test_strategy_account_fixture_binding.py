import sqlite3

import pytest

from omegaplus_engine.strategy.account_forecast_ledger import AccountScopedForecastLedger


def _publish(ledger, account, forecast="same-forecast"):
    ledger.record_published_forecast(
        account, "over_2_5", "champion", forecast,
        "2026-12-17T10:00:00Z", {"fixture": "pending-review"},
    )


def _bind(ledger, account, forecast="same-forecast", **overrides):
    values = {
        "canonical_match_id": "canonical-match-77",
        "competition": "Premier Division",
        "home_team": "Alpha FC",
        "away_team": "Beta FC",
        "kickoff_utc": "2026-12-17T18:00:00Z",
        "mapping_provenance": "reviewed-fixture-map:v2",
        "reviewed_by": "fixture-reviewer-1",
        "bound_at_utc": "2026-12-17T10:05:00Z",
    }
    values.update(overrides)
    return ledger.record_fixture_binding(account, forecast, **values)


def test_fixture_binding_is_account_scoped_even_for_identical_ids():
    ledger = AccountScopedForecastLedger()
    _publish(ledger, "acct-a")
    _publish(ledger, "acct-b")
    _bind(ledger, "acct-a", home_team="Alpha")
    _bind(ledger, "acct-b", home_team="Gamma")
    a = ledger.get_fixture_binding_for_account("acct-a", "same-forecast")
    b = ledger.get_fixture_binding_for_account("acct-b", "same-forecast")
    assert a["home_team"] == "Alpha"
    assert b["home_team"] == "Gamma"
    assert a["binding_fingerprint"] != b["binding_fingerprint"]


def test_fixture_binding_is_idempotent_but_conflicting_rebinding_is_rejected():
    ledger = AccountScopedForecastLedger()
    _publish(ledger, "acct-a")
    first = _bind(ledger, "acct-a")
    second = _bind(ledger, "acct-a")
    assert second == {**first, "status": "existing_binding_reused"}
    with pytest.raises(ValueError, match="conflicting fixture binding"):
        _bind(ledger, "acct-a", home_team="Changed FC")


def test_fixture_binding_requires_existing_forecast_in_same_account():
    ledger = AccountScopedForecastLedger()
    _publish(ledger, "acct-a")
    with pytest.raises(KeyError, match="this account"):
        _bind(ledger, "acct-b")


def test_fixture_binding_cannot_precede_publication():
    ledger = AccountScopedForecastLedger()
    _publish(ledger, "acct-a")
    with pytest.raises(ValueError, match="cannot precede"):
        _bind(ledger, "acct-a", bound_at_utc="2026-12-17T09:59:59Z")


@pytest.mark.parametrize("field,value", [
    ("canonical_match_id", " "),
    ("competition", ""),
    ("home_team", ""),
    ("away_team", " "),
    ("mapping_provenance", ""),
    ("reviewed_by", ""),
])
def test_fixture_binding_rejects_missing_identity_or_review_provenance(field, value):
    ledger = AccountScopedForecastLedger()
    _publish(ledger, "acct-a")
    with pytest.raises(ValueError):
        _bind(ledger, "acct-a", **{field: value})


def test_fixture_binding_rejects_same_home_and_away_team():
    ledger = AccountScopedForecastLedger()
    _publish(ledger, "acct-a")
    with pytest.raises(ValueError, match="different"):
        _bind(ledger, "acct-a", away_team="alpha fc")


def test_fixture_binding_rows_are_immutable():
    ledger = AccountScopedForecastLedger()
    _publish(ledger, "acct-a")
    _bind(ledger, "acct-a")
    with pytest.raises(sqlite3.IntegrityError, match="immutable"):
        ledger._db.execute(
            """UPDATE account_forecast_fixture_bindings
               SET home_team='Tampered FC' WHERE account_id='acct-a'"""
        )
    with pytest.raises(sqlite3.IntegrityError, match="immutable"):
        ledger._db.execute(
            "DELETE FROM account_forecast_fixture_bindings WHERE account_id='acct-a'"
        )


def test_fixture_binding_lookup_does_not_fall_back_to_another_account():
    ledger = AccountScopedForecastLedger()
    _publish(ledger, "acct-a")
    _bind(ledger, "acct-a")
    assert ledger.get_fixture_binding_for_account("acct-b", "same-forecast") is None
