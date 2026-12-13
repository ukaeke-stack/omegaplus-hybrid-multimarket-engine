import json
from datetime import datetime, timezone
from decimal import Decimal

import pytest

from omegaplus_engine.data.odds_api_adapter import OddsApiHistoricalSnapshotAdapter
from omegaplus_engine.data.odds_pipeline import import_registered_odds_snapshot


UTC = timezone.utc
SNAPSHOT = datetime(2025, 8, 1, 12, tzinfo=UTC)
RETRIEVED = datetime(2026, 12, 13, 13, tzinfo=UTC)


def payload(timestamp="2025-08-01T12:00:00Z", commence="2025-08-01T15:00:00Z"):
    return {
        "timestamp": timestamp,
        "previous_timestamp": "2025-08-01T11:55:00Z",
        "next_timestamp": "2025-08-01T12:05:00Z",
        "data": [{
            "id": "event-123",
            "sport_key": "soccer_epl",
            "commence_time": commence,
            "home_team": "Home FC",
            "away_team": "Away FC",
            "bookmakers": [{
                "key": "book-a",
                "title": "Book A",
                "last_update": "2025-08-01T11:59:00Z",
                "markets": [{
                    "key": "totals",
                    "outcomes": [
                        {"name": "Over", "price": 1.90, "point": 2.5},
                        {"name": "Under", "price": 1.95, "point": 2.5},
                    ],
                }],
            }],
        }],
    }


def make_adapter(tmp_path, response=None, calls=None):
    calls = calls if calls is not None else []
    def transport(url, api_key, timeout):
        calls.append((url, api_key, timeout))
        return json.dumps(response or payload()).encode("utf-8")
    return OddsApiHistoricalSnapshotAdapter(
        "soccer_epl", "uk", "totals", SNAPSHOT,
        tmp_path / "raw" / "snapshot.json",
        api_key="test-secret",
        transport=transport,
        clock=lambda: RETRIEVED,
    ), calls


def test_historical_odds_adapter_normalizes_decimal_quotes(tmp_path):
    adapter, calls = make_adapter(tmp_path)

    quotes = adapter.fetch_quotes()

    assert len(quotes) == 2
    assert quotes[0].source == "the-odds-api"
    assert quotes[0].match_id == "event-123"
    assert quotes[0].market == "totals"
    assert quotes[0].line == Decimal("2.5")
    assert quotes[0].decimal_odds == Decimal("1.90")
    assert quotes[0].quoted_at_utc == SNAPSHOT
    assert quotes[0].retrieved_at_utc == RETRIEVED
    assert calls[0][1] == "test-secret"
    assert "test-secret" not in adapter.request_url


def test_historical_odds_adapter_reuses_raw_snapshot_cache(tmp_path):
    adapter, calls = make_adapter(tmp_path)

    first = adapter.fetch_quotes()
    second = adapter.fetch_quotes()

    assert first == second
    assert len(calls) == 1
    cached = json.loads(adapter.path.read_text(encoding="utf-8"))
    assert cached["provider"] == "the-odds-api"
    assert "test-secret" not in adapter.path.read_text(encoding="utf-8")


def test_historical_odds_adapter_requires_api_key_for_network_fetch(tmp_path, monkeypatch):
    monkeypatch.delenv("THE_ODDS_API_KEY", raising=False)
    adapter = OddsApiHistoricalSnapshotAdapter(
        "soccer_epl", "uk", "totals", SNAPSHOT,
        tmp_path / "raw.json", api_key=None,
    )

    with pytest.raises(ValueError, match="THE_ODDS_API_KEY"):
        adapter.fetch_quotes()


def test_historical_odds_adapter_rejects_snapshot_after_requested_cutoff(tmp_path):
    adapter, _ = make_adapter(tmp_path, payload(timestamp="2025-08-01T12:05:00Z"))

    with pytest.raises(ValueError, match="later than requested"):
        adapter.fetch_quotes()


def test_historical_odds_adapter_excludes_started_events(tmp_path):
    adapter, _ = make_adapter(
        tmp_path,
        payload(commence="2025-08-01T11:00:00Z"),
    )

    with pytest.raises(ValueError, match="no eligible pre-match"):
        adapter.fetch_quotes()


def test_historical_odds_adapter_rejects_missing_market_outcomes(tmp_path):
    bad = payload()
    bad["data"][0]["bookmakers"][0]["markets"][0]["outcomes"] = None
    adapter, _ = make_adapter(tmp_path, bad)

    with pytest.raises(ValueError, match="outcomes must be an array"):
        adapter.fetch_quotes()


def test_historical_odds_snapshot_import_requires_enabled_registry(tmp_path):
    adapter, _ = make_adapter(tmp_path)
    registry = tmp_path / "registry.json"
    registry.write_text(json.dumps([{
        "source_id": "the-odds-api",
        "provider_name": "The Odds API",
        "source_type": "licensed_feed",
        "enabled": False,
    }]), encoding="utf-8")

    with pytest.raises(ValueError, match="source is disabled"):
        import_registered_odds_snapshot(adapter, registry, tmp_path / "out")


def test_historical_odds_snapshot_import_writes_hash_manifest(tmp_path):
    adapter, _ = make_adapter(tmp_path)
    registry = tmp_path / "registry.json"
    registry.write_text(json.dumps([{
        "source_id": "the-odds-api",
        "provider_name": "The Odds API",
        "source_type": "licensed_feed",
        "enabled": True,
    }]), encoding="utf-8")

    count, csv_path, manifest_path = import_registered_odds_snapshot(
        adapter, registry, tmp_path / "out"
    )

    assert count == 2
    assert csv_path.is_file()
    assert manifest_path.is_file()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["quote_count"] == 2
    assert manifest["match_count"] == 1
    assert manifest["raw_response_sha256"]
    assert manifest["normalized_quotes_sha256"]


def test_historical_odds_adapter_exposes_pre_match_provider_events(tmp_path):
    adapter, _ = make_adapter(tmp_path)

    events = adapter.fetch_events()

    assert len(events) == 1
    assert events[0].provider_event_id == "event-123"
    assert events[0].home_team == "Home FC"
    assert events[0].source == "the-odds-api"


def test_odds_import_can_strictly_crosswalk_to_canonical_match_ids(tmp_path):
    from omegaplus_engine.data.ingest import MatchRecord

    adapter, _ = make_adapter(tmp_path)
    registry = tmp_path / "registry.json"
    registry.write_text(json.dumps([{
        "source_id": "the-odds-api",
        "provider_name": "The Odds API",
        "source_type": "licensed_feed",
        "enabled": True,
    }]), encoding="utf-8")
    canonical = MatchRecord(
        match_id="canonical-epl-123",
        kickoff_utc=datetime(2025, 8, 1, 15, tzinfo=UTC),
        competition="Premier League",
        home_team="Home FC",
        away_team="Away FC",
        home_goals=1,
        away_goals=0,
        source="wfd",
        retrieved_at_utc=RETRIEVED,
    )

    count, csv_path, manifest_path = import_registered_odds_snapshot(
        adapter,
        registry,
        tmp_path / "out",
        canonical_matches=[canonical],
    )

    assert count == 2
    normalized = csv_path.read_text(encoding="utf-8")
    assert "canonical-epl-123" in normalized
    assert "event-123" not in normalized
    crosswalk = tmp_path / "out" / "event-crosswalk.csv"
    assert crosswalk.is_file()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["crosswalk_match_count"] == 1
    assert manifest["canonical_crosswalk_sha256"]


def test_odds_import_fails_closed_on_unmatched_canonical_fixture(tmp_path):
    from omegaplus_engine.data.ingest import MatchRecord

    adapter, _ = make_adapter(tmp_path)
    registry = tmp_path / "registry.json"
    registry.write_text(json.dumps([{
        "source_id": "the-odds-api",
        "provider_name": "The Odds API",
        "source_type": "licensed_feed",
        "enabled": True,
    }]), encoding="utf-8")
    canonical = MatchRecord(
        match_id="different-fixture",
        kickoff_utc=datetime(2025, 8, 1, 15, tzinfo=UTC),
        competition="Premier League",
        home_team="Different Home",
        away_team="Different Away",
        home_goals=0,
        away_goals=0,
        source="wfd",
        retrieved_at_utc=RETRIEVED,
    )

    with pytest.raises(ValueError, match="without canonical fixture"):
        import_registered_odds_snapshot(
            adapter,
            registry,
            tmp_path / "out",
            canonical_matches=[canonical],
        )
