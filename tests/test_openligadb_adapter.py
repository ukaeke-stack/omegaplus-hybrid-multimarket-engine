import json
from datetime import datetime, timezone

import pytest

from omegaplus_engine.data.openligadb import OpenLigaDBSeasonAdapter


UTC = timezone.utc
RETRIEVED = datetime(2026, 12, 13, 12, tzinfo=UTC)


def match_payload(**overrides):
    item = {
        "matchID": 9876,
        "matchDateTimeUTC": "2025-08-01T15:30:00Z",
        "leagueName": "Test League",
        "leagueShortcut": "bl1",
        "matchIsFinished": True,
        "team1": {"teamName": "Home FC"},
        "team2": {"teamName": "Away FC"},
        "matchResults": [{
            "resultOrderID": 1,
            "resultTypeKind": "After90Minutes",
            "pointsTeam1": 2,
            "pointsTeam2": 1,
        }],
    }
    item.update(overrides)
    return item


def adapter(tmp_path, payload, calls=None):
    calls = calls if calls is not None else []
    def transport(url, timeout, user_agent):
        calls.append((url, timeout, user_agent))
        return json.dumps(payload).encode("utf-8")
    return OpenLigaDBSeasonAdapter(
        "bl1", 2025, tmp_path / "raw" / "season.json",
        transport=transport, clock=lambda: RETRIEVED,
    ), calls


def test_openligadb_adapter_normalizes_finished_90_minute_results(tmp_path):
    instance, calls = adapter(tmp_path, [match_payload(), {
        **match_payload(matchID=9877, matchIsFinished=False),
    }])

    records = instance.fetch_matches()

    assert len(records) == 1
    assert records[0].match_id == "openligadb:9876"
    assert records[0].home_goals == 2
    assert records[0].away_goals == 1
    assert records[0].source == "openligadb"
    assert records[0].retrieved_at_utc == RETRIEVED
    assert len(calls) == 1
    assert instance.path.is_file()


def test_openligadb_adapter_reuses_cached_response_without_network_call(tmp_path):
    instance, calls = adapter(tmp_path, [match_payload()])
    first = instance.fetch_matches()
    second = instance.fetch_matches()

    assert first == second
    assert len(calls) == 1
    envelope = json.loads(instance.path.read_text(encoding="utf-8"))
    assert envelope["provider"] == "openligadb"
    assert envelope["retrieved_at_utc"] == "2026-12-13T12:00:00Z"


def test_openligadb_adapter_rejects_wrong_league_season_cache(tmp_path):
    instance, _ = adapter(tmp_path, [match_payload()])
    instance.path.parent.mkdir(parents=True)
    instance.path.write_text(json.dumps({
        "request_url": "https://api.openligadb.de/getmatchdata/bl2/2025",
        "retrieved_at_utc": "2026-12-13T12:00:00Z",
        "payload": [match_payload()],
    }), encoding="utf-8")

    with pytest.raises(ValueError, match="does not match"):
        instance.fetch_matches()


def test_openligadb_adapter_requires_explicit_regular_time_result(tmp_path):
    item = match_payload(matchResults=[{
        "resultOrderID": 2,
        "resultTypeKind": "AfterExtraTime",
        "pointsTeam1": 3,
        "pointsTeam2": 1,
    }])
    instance, _ = adapter(tmp_path, [item])

    with pytest.raises(ValueError, match="After90Minutes"):
        instance.fetch_matches()


def test_openligadb_adapter_rejects_ambiguous_full_time_versions(tmp_path):
    item = match_payload(matchResults=[
        {
            "resultOrderID": 1, "resultTypeKind": "After90Minutes",
            "pointsTeam1": 1, "pointsTeam2": 0,
        },
        {
            "resultOrderID": 1, "resultTypeKind": "After90Minutes",
            "pointsTeam1": 2, "pointsTeam2": 0,
        },
    ])
    instance, _ = adapter(tmp_path, [item])

    with pytest.raises(ValueError, match="ambiguous"):
        instance.fetch_matches()


def test_openligadb_adapter_rejects_naive_kickoff(tmp_path):
    instance, _ = adapter(tmp_path, [match_payload(matchDateTimeUTC="2025-08-01T15:30:00")])

    with pytest.raises(ValueError, match="timezone"):
        instance.fetch_matches()


def test_openligadb_adapter_rejects_empty_payload(tmp_path):
    instance, _ = adapter(tmp_path, [])

    with pytest.raises(ValueError, match="contains no matches"):
        instance.fetch_matches()


def test_openligadb_cache_can_flow_through_registered_import_pipeline(tmp_path):
    from omegaplus_engine.data.pipeline import import_registered_source

    instance, _ = adapter(tmp_path, [match_payload()])
    registry = tmp_path / "registry.json"
    registry.write_text(json.dumps([{
        "source_id": "openligadb",
        "provider_name": "OpenLigaDB",
        "source_type": "public_dataset",
        "enabled": True,
    }]), encoding="utf-8")

    result = import_registered_source(instance, registry, tmp_path / "artifacts")

    assert result.row_count == 1
    assert result.dataset_path.is_file()
    assert result.manifest_path.is_file()
    manifest = json.loads(result.manifest_path.read_text(encoding="utf-8"))
    assert manifest["source_id"] == "openligadb"
    assert manifest["source_sha256"]


def test_openligadb_adapter_rejects_cache_with_wrong_provider_identity(tmp_path):
    instance, _ = adapter(tmp_path, [match_payload()])
    instance.path.parent.mkdir(parents=True)
    instance.path.write_text(json.dumps({
        "provider": "another-provider",
        "request_url": instance.request_url,
        "retrieved_at_utc": "2026-12-13T12:00:00Z",
        "payload": [match_payload()],
    }), encoding="utf-8")

    with pytest.raises(ValueError, match="provider and league-season"):
        instance.fetch_matches()


def test_openligadb_adapter_rejects_zero_match_id(tmp_path):
    instance, _ = adapter(tmp_path, [match_payload(matchID=0)])

    with pytest.raises(ValueError, match="positive integer"):
        instance.fetch_matches()


def test_openligadb_adapter_rejects_match_from_another_competition(tmp_path):
    instance, _ = adapter(tmp_path, [match_payload(leagueShortcut="bl2")])

    with pytest.raises(ValueError, match="another league"):
        instance.fetch_matches()


def test_openligadb_adapter_rejects_finished_match_kickoff_after_retrieval(tmp_path):
    instance, _ = adapter(
        tmp_path,
        [match_payload(matchDateTimeUTC="2027-01-01T15:30:00Z")],
    )

    with pytest.raises(ValueError, match="kickoff after retrieval"):
        instance.fetch_matches()
