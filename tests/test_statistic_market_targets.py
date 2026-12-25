from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.data.fixture_statistics import (
    FixtureStatisticsStore,
    fixture_statistics_to_records,
)
from omegaplus_engine.markets.statistic_targets import (
    InsufficientStatisticEvidence,
    StatisticMarketContract,
    derive_statistic_market_target,
    derive_statistic_market_targets,
)


NOW = datetime(2026, 12, 19, 12, tzinfo=timezone.utc)


def response(home_shots=14, away_shots=9, home_corners=7, away_corners=4):
    return [
        {
            "team": {"id": 10, "name": "Home FC"},
            "statistics": [
                {"type": "Total Shots", "value": home_shots},
                {"type": "Shots on Goal", "value": 6},
                {"type": "Corner Kicks", "value": home_corners},
                {"type": "Yellow Cards", "value": 2},
                {"type": "Red Cards", "value": 0},
            ],
        },
        {
            "team": {"id": 20, "name": "Away FC"},
            "statistics": [
                {"type": "Total Shots", "value": away_shots},
                {"type": "Shots on Goal", "value": 3},
                {"type": "Corner Kicks", "value": away_corners},
                {"type": "Yellow Cards", "value": 1},
                {"type": "Red Cards", "value": 0},
            ],
        },
    ]


def stored_snapshot(payload=None, *, retrieved_at=NOW):
    rows = fixture_statistics_to_records(
        123, response() if payload is None else payload,
        retrieved_at_utc=retrieved_at,
    )
    store = FixtureStatisticsStore()
    for row in rows:
        store.record_team_statistics(row)
    snapshot = store.latest_snapshot_for_fixture("api-football:123")
    return store, snapshot


def test_match_total_shots_and_corners_are_derived_from_both_teams():
    store, snapshot = stored_snapshot()
    try:
        shots = derive_statistic_market_target(
            snapshot,
            StatisticMarketContract("total_shots", "over", "20.5", "match_total"),
        )
        corners = derive_statistic_market_target(
            snapshot,
            StatisticMarketContract("corners", "over", "10.5", "match_total"),
        )
        assert shots.observed_value == 23
        assert shots.target is True
        assert corners.observed_value == 11
        assert corners.target is True
        assert shots.fixture_id == "api-football:123"
    finally:
        store.close()


def test_team_specific_shots_uses_explicit_provider_team_id():
    store, snapshot = stored_snapshot()
    try:
        result = derive_statistic_market_target(
            snapshot,
            StatisticMarketContract(
                "total_shots", "over", "13.5", "team_total", team_id=10
            ),
        )
        assert result.observed_value == 14
        assert result.target is True
    finally:
        store.close()


def test_yellow_and_red_cards_remain_separate_metrics():
    store, snapshot = stored_snapshot()
    try:
        yellow = derive_statistic_market_target(
            snapshot,
            StatisticMarketContract("yellow_cards", "over", "2.5", "match_total"),
        )
        red = derive_statistic_market_target(
            snapshot,
            StatisticMarketContract("red_cards", "under", "0.5", "match_total"),
        )
        assert yellow.observed_value == 3
        assert yellow.target is True
        assert red.observed_value == 0
        assert red.target is True
    finally:
        store.close()


def test_multiple_statistic_market_targets_are_separate():
    store, snapshot = stored_snapshot()
    try:
        results = derive_statistic_market_targets(
            snapshot,
            contracts=(
                StatisticMarketContract("total_shots", "over", "20.5", "match_total"),
                StatisticMarketContract("shots_on_target", "over", "8.5", "match_total"),
                StatisticMarketContract("corners", "under", "12.5", "match_total"),
            ),
        )
        assert [item.observed_value for item in results] == [23, 9, 11]
        assert [item.target for item in results] == [True, True, True]
    finally:
        store.close()


def test_partial_team_response_cannot_settle_match_total():
    partial = response()[:1]
    store, snapshot = stored_snapshot(partial)
    try:
        with pytest.raises(InsufficientStatisticEvidence, match="exactly two teams"):
            derive_statistic_market_target(
                snapshot,
                StatisticMarketContract("total_shots", "over", "20.5", "match_total"),
            )
    finally:
        store.close()


def test_null_or_missing_metric_cannot_be_replaced_with_a_proxy():
    payload = response()
    payload[0]["statistics"][0]["value"] = None
    store, snapshot = stored_snapshot(payload)
    try:
        with pytest.raises(InsufficientStatisticEvidence, match="is null"):
            derive_statistic_market_target(
                snapshot,
                StatisticMarketContract("total_shots", "over", "20.5", "match_total"),
            )
    finally:
        store.close()

    payload = response()
    payload[0]["statistics"] = [
        item for item in payload[0]["statistics"] if item["type"] != "Total Shots"
    ]
    store, snapshot = stored_snapshot(payload)
    try:
        with pytest.raises(InsufficientStatisticEvidence, match="missing"):
            derive_statistic_market_target(
                snapshot,
                StatisticMarketContract("total_shots", "over", "20.5", "match_total"),
            )
    finally:
        store.close()


def test_duplicate_metric_observations_in_one_snapshot_are_ambiguous():
    store, _ = stored_snapshot()
    try:
        first = fixture_statistics_to_records(123, response(), retrieved_at_utc=NOW)
        changed = fixture_statistics_to_records(
            123, response(home_shots=15), retrieved_at_utc=NOW
        )
        for row in first[:1] + changed[:1]:
            store.record_team_statistics(row)
        snapshot = store.latest_snapshot_for_fixture("api-football:123")
        with pytest.raises(InsufficientStatisticEvidence, match="ambiguous"):
            derive_statistic_market_target(
                snapshot,
                StatisticMarketContract("total_shots", "over", "20.5", "match_total"),
            )
    finally:
        store.close()


def test_mixed_retrieval_times_and_fixtures_are_rejected():
    store, snapshot = stored_snapshot()
    try:
        mixed_time = [dict(row) for row in snapshot]
        mixed_time[0]["retrieved_at_utc"] = (
            NOW + timedelta(minutes=1)
        ).isoformat().replace("+00:00", "Z")
        with pytest.raises(InsufficientStatisticEvidence, match="retrieval timestamp"):
            derive_statistic_market_target(
                mixed_time,
                StatisticMarketContract("total_shots", "over", "20.5", "match_total"),
            )
        mixed_fixture = [dict(row) for row in snapshot]
        mixed_fixture[0]["fixture_id"] = "api-football:999"
        with pytest.raises(InsufficientStatisticEvidence, match="multiple fixtures"):
            derive_statistic_market_target(
                mixed_fixture,
                StatisticMarketContract("total_shots", "over", "20.5", "match_total"),
            )
    finally:
        store.close()


@pytest.mark.parametrize("line", ["20", "20.25", "20.75", "NaN", "Infinity", "-0.5"])
def test_unsupported_statistic_lines_are_rejected(line):
    store, snapshot = stored_snapshot()
    try:
        with pytest.raises(ValueError, match="half-goal"):
            derive_statistic_market_target(
                snapshot,
                StatisticMarketContract("total_shots", "over", line, "match_total"),
            )
    finally:
        store.close()


def test_rejects_unsupported_market_settlement_and_aggregation():
    store, snapshot = stored_snapshot()
    try:
        contracts = [
            StatisticMarketContract("total_shots", "over", "20.5", "match_total", period="first_half"),
            StatisticMarketContract("total_shots", "over", "20.5", "match_total", settlement_rules="bookmaker_custom"),
            StatisticMarketContract("total_shots", "over", "20.5", "team_total"),
            StatisticMarketContract("total_shots", "over", "20.5", "other"),
            StatisticMarketContract("total_cards", "over", "4.5", "match_total"),
        ]
        for contract in contracts:
            with pytest.raises(ValueError):
                derive_statistic_market_target(snapshot, contract)
    finally:
        store.close()


def test_latest_snapshot_uses_one_retrieval_time_and_not_mixed_history():
    store, _ = stored_snapshot()
    try:
        later = NOW + timedelta(minutes=5)
        changed_rows = fixture_statistics_to_records(
            123, response(home_shots=16, away_shots=12), retrieved_at_utc=later
        )
        for row in changed_rows:
            store.record_team_statistics(row)
        latest = store.latest_snapshot_for_fixture("api-football:123")
        result = derive_statistic_market_target(
            latest,
            StatisticMarketContract("total_shots", "over", "25.5", "match_total"),
        )
        assert result.observed_value == 28
        assert result.retrieved_at_utc == later.isoformat().replace("+00:00", "Z")
    finally:
        store.close()
