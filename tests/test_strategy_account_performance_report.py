from datetime import datetime, timedelta, timezone

from omegaplus_engine.strategy.account_forecast_ledger import AccountScopedForecastLedger
from omegaplus_engine.strategy.account_performance_report import AccountPerformanceReportService


def publish(ledger, account, forecast_id, published_at="2026-12-17T10:00:00Z"):
    return ledger.record_published_forecast(
        account, "over_2_5", "champion", forecast_id, published_at,
        {"match_id": forecast_id},
    )


def settle(ledger, account, forecast_id, settlement_id, outcome, settled_at):
    goals = (2, 1) if outcome else (1, 1)
    settled = datetime.fromisoformat(settled_at.replace("Z", "+00:00"))
    retrieved = (settled + timedelta(minutes=5)).isoformat().replace("+00:00", "Z")
    return ledger.record_verified_settlement(
        account, forecast_id, settlement_id,
        home_goals=goals[0], away_goals=goals[1],
        source_provenance="upstream-adapter-reference",
        settled_at_utc=settled_at,
        retrieved_at_utc=retrieved,
    )


def test_report_is_account_scoped_and_excludes_pending_from_accuracy():
    ledger = AccountScopedForecastLedger()
    publish(ledger, "acct-a", "same-id")
    publish(ledger, "acct-a", "a-pending")
    publish(ledger, "acct-b", "same-id")
    settle(ledger, "acct-a", "same-id", "settle-a", 1, "2026-12-17T22:30:00Z")
    settle(ledger, "acct-b", "same-id", "settle-b", 0, "2026-12-17T22:30:00Z")

    report = AccountPerformanceReportService(ledger).build("acct-a", page_size=1)
    assert report["forecast_count"] == 2
    assert report["settled_count"] == 1
    assert report["pending_count"] == 1
    assert report["overall"]["wins"] == 1
    assert report["overall"]["losses"] == 0
    assert report["overall"]["accuracy"] == 1.0
    assert report["daily"][0]["settlement_day_wat"] == "2026-12-17"
    assert report["probability_metrics"] is None
    assert report["settlement_evidence"][0]["settlement_id"] == "settle-a"
    assert report["settlement_evidence"][0]["forecast_id"] == "same-id"
    assert report["report_id"] == report["report_fingerprint"]


def test_daily_buckets_use_nigeria_calendar_date_and_cumulative_counts():
    ledger = AccountScopedForecastLedger()
    for forecast_id in ("f-1", "f-2", "f-3"):
        publish(ledger, "acct-a", forecast_id)
    # 23:30 UTC is 00:30 the following day in Nigeria (UTC+1).
    settle(ledger, "acct-a", "f-1", "s-1", 1, "2026-12-17T23:30:00Z")
    settle(ledger, "acct-a", "f-2", "s-2", 0, "2026-12-18T10:00:00Z")
    settle(ledger, "acct-a", "f-3", "s-3", 1, "2026-12-18T23:30:00Z")

    report = AccountPerformanceReportService(ledger).build("acct-a")
    assert [row["settlement_day_wat"] for row in report["daily"]] == [
        "2026-12-18", "2026-12-19"
    ]
    first, second = report["daily"]
    assert first["wins"] == 1
    assert first["losses"] == 1
    assert first["cumulative"]["settled_count"] == 2
    assert first["cumulative"]["accuracy"] == 0.5
    assert second["wins"] == 1
    assert second["cumulative"]["settled_count"] == 3
    assert second["cumulative"]["accuracy"] == 2 / 3


def test_report_rejects_non_over_2_5_market():
    ledger = AccountScopedForecastLedger()
    try:
        AccountPerformanceReportService(ledger).build("acct-a", market_id="btts")
    except ValueError as exc:
        assert "Over 2.5 only" in str(exc)
    else:
        raise AssertionError("non-Over 2.5 report was accepted")
