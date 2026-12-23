from datetime import date, datetime, timezone

import pytest

from omegaplus_engine.data.schema_v3 import (
    CanonicalMatchV3,
    canonical_v3_sha256,
    read_v3_snapshot,
    to_feature_match_record,
    write_v3_snapshot,
)


def record(sport_id="football", match_id="same-provider-id", **changes):
    values = dict(
        sport_id=sport_id,
        match_id=match_id,
        competition_id="league-1",
        competition_name="Example League",
        country="Example",
        season="2025-26",
        round="1",
        match_date=date(2025, 8, 1),
        kickoff_utc=datetime(2025, 8, 1, 15, tzinfo=timezone.utc),
        date_precision="timestamp",
        home_team="Home FC",
        away_team="Away FC",
        home_goals=2,
        away_goals=1,
        source="provider-a",
        retrieved_at_utc=datetime(2025, 8, 1, 18, tzinfo=timezone.utc),
        upstream_source="provider",
        upstream_source_url="https://example.org/match",
        upstream_licence="CC0",
    )
    values.update(changes)
    return CanonicalMatchV3(**values)


def test_v3_requires_registered_explicit_sport_identity():
    with pytest.raises(ValueError, match="sport_id"):
        record(sport_id="")
    with pytest.raises(ValueError, match="unknown sport_id"):
        record(sport_id="unknown_sport")


def test_v3_identity_is_composite_and_allows_provider_id_reuse():
    football = record("football")
    basketball = record("basketball")
    assert football.match_id == basketball.match_id
    assert football.identity == ("football", "same-provider-id")
    assert basketball.identity == ("basketball", "same-provider-id")


def test_v3_snapshot_round_trip_preserves_sport_and_provenance(tmp_path):
    rows = [record("basketball"), record("football")]
    path = tmp_path / "canonical-v3.csv"
    write_v3_snapshot(rows, path)
    loaded = read_v3_snapshot(path)
    assert [item.identity for item in loaded] == [
        ("basketball", "same-provider-id"),
        ("football", "same-provider-id"),
    ]
    assert loaded[0].upstream_licence == "CC0"
    assert canonical_v3_sha256(rows) == canonical_v3_sha256(loaded)


def test_v3_snapshot_rejects_duplicate_composite_identity(tmp_path):
    path = tmp_path / "duplicate.csv"
    with pytest.raises(ValueError, match="duplicate"):
        write_v3_snapshot([record(), record()], path)


def test_v3_snapshot_rejects_legacy_v2_header(tmp_path):
    path = tmp_path / "legacy-v2.csv"
    path.write_text("match_id,competition_id\nold,league\n", encoding="utf-8")
    with pytest.raises(ValueError, match="canonical-match-v3"):
        read_v3_snapshot(path)


def test_v3_date_only_record_cannot_enter_kickoff_features():
    row = record(date_precision="date", kickoff_utc=None)
    with pytest.raises(ValueError, match="date-only"):
        to_feature_match_record(row)


def test_v3_feature_bridge_preserves_sport_identity():
    row = record("basketball")
    bridged = to_feature_match_record(row)
    assert bridged.match_id == row.match_id
    assert bridged.sport_id == "basketball"
    assert bridged.kickoff_utc == row.kickoff_utc


def test_v3_nonfootball_record_cannot_be_used_as_over25_target():
    row = record("basketball")
    with pytest.raises(ValueError, match="football-specific"):
        _ = row.over_2_5



def test_wfd_conversion_sets_football_at_source_boundary():
    from omegaplus_engine.data.adapters_wfd import WorldFootballDatabaseRecord
    from omegaplus_engine.data.schema_v3 import from_wfd_record

    source = WorldFootballDatabaseRecord(
        match_id="wfd-1",
        competition_id="eng1",
        competition_name="Example League",
        country="England",
        season="2024-25",
        round="1",
        match_date=date(2024, 8, 1),
        kickoff_utc=None,
        date_precision="date",
        home_team="Home FC",
        away_team="Away FC",
        home_goals=2,
        away_goals=1,
        upstream_source="World Football Database",
        upstream_source_url="https://example.org/wfd",
        upstream_licence="CC0",
        source_row_number=2,
    )
    converted = from_wfd_record(
        source, retrieved_at_utc=datetime(2026, 12, 23, tzinfo=timezone.utc)
    )
    assert converted.sport_id == "football"
    assert converted.kickoff_utc is None
    assert converted.date_precision == "date"
