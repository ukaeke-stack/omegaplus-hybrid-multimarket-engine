


def test_forecast_history_pages_are_stable_and_cohort_scoped():
    ledger = ShadowForecastLedger()
    item, benchmark = candidate(), candidate(180)
    for index in range(5):
        record(ledger, item, benchmark, index, probability=0.55 + index * 0.05)

    first = ledger.list_forecasts_page(item.market_id, item.candidate_id, limit=2)
    second = ledger.list_forecasts_page(
        item.market_id, item.candidate_id, limit=2, cursor=first["next_cursor"]
    )
    third = ledger.list_forecasts_page(
        item.market_id, item.candidate_id, limit=2, cursor=second["next_cursor"]
    )

    ids = [row["match_id"] for page in (first, second, third) for row in page["items"]]
    assert ids == [f"fixture-{index}" for index in range(5)]
    assert first["has_more"] is True
    assert second["has_more"] is True
    assert third["has_more"] is False
    assert third["next_cursor"] is None
    assert len(set(ids)) == 5
    ledger.close()


def test_forecast_history_pages_reject_bad_limits_and_foreign_cursors():
    ledger = ShadowForecastLedger()
    item, benchmark = candidate(), candidate(180)
    record(ledger, item, benchmark, 0)
    page = ledger.list_forecasts_page(item.market_id, item.candidate_id, limit=1)

    with pytest.raises(ValueError, match="between 1 and 100"):
        ledger.list_forecasts_page(item.market_id, item.candidate_id, limit=0)
    with pytest.raises(ValueError, match="malformed"):
        ledger.list_forecasts_page(item.market_id, item.candidate_id, cursor="not-a-cursor")
    with pytest.raises(ValueError, match="does not match"):
        ledger.list_forecasts_page("another-market", item.candidate_id, cursor=page["next_cursor"])

    ledger.close()
