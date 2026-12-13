from datetime import date, datetime, timezone
import hashlib

import pytest

from omegaplus_engine.data.adapters_wfd import WorldFootballDatabaseCsvAdapter
from omegaplus_engine.data.schema_v2 import (
    CanonicalMatchV2, canonical_v2_sha256, from_wfd_record,
    read_v2_snapshot, to_feature_match_record, write_v2_snapshot,
)


def record(**changes):
    values = dict(
        match_id="wfd-r2-aabb", competition_id="eng1",
        competition_name="Example League", country="England", season="2024-25",
        round=None, match_date=date(2024, 8, 1), kickoff_utc=None,
        date_precision="date", home_team="Home FC", away_team="Away FC",
        home_goals=2, away_goals=1, source="world_football_database_v1",
        retrieved_at_utc=datetime(2026, 12, 13, tzinfo=timezone.utc),
        upstream_source="Open source", upstream_source_url="https://example.org/match",
        upstream_licence="CC0",
    )
    values.update(changes)
    return CanonicalMatchV2(**values)


def test_v2_round_trip_keeps_date_only_and_provenance(tmp_path):
    path = tmp_path / "canonical-v2.csv"
    original = record()
    write_v2_snapshot([original], path)
    loaded = read_v2_snapshot(path)[0]
    assert loaded.match_date == date(2024, 8, 1)
    assert loaded.kickoff_utc is None
    assert loaded.date_precision == "date"
    assert loaded.upstream_source == "Open source"
    assert loaded.upstream_source_url == "https://example.org/match"
    assert loaded.upstream_licence == "CC0"
    assert canonical_v2_sha256([original]) == canonical_v2_sha256([loaded])


def test_v2_timestamp_requires_timezone_aware_kickoff():
    with pytest.raises(ValueError, match="timezone-aware"):
        record(date_precision="timestamp", kickoff_utc=datetime(2024, 8, 1, 15, 0))


def test_v2_date_only_rejects_fake_kickoff():
    with pytest.raises(ValueError, match="cannot claim"):
        record(kickoff_utc=datetime(2024, 8, 1, tzinfo=timezone.utc))


def test_v2_rejects_missing_upstream_license():
    with pytest.raises(ValueError, match="upstream_licence"):
        record(upstream_licence="")


def test_wfd_adapter_records_convert_to_v2_without_provenance_loss(tmp_path):
    content = (
        "competition_id,competition_name,country,season,round,date,home_team,away_team,"
        "home_goals,away_goals,upstream_source,upstream_source_url,upstream_licence\n"
        "eng1,Example League,England,2024-25,1,2024-08-01,Home FC,Away FC,2,1,"
        "Open source,https://example.org/match,CC0\n"
    )
    path = tmp_path / "wfd.csv"
    path.write_text(content, encoding="utf-8")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    source_record = WorldFootballDatabaseCsvAdapter(
        path, expected_sha256=digest
    ).fetch_matches()[0]
    converted = from_wfd_record(
        source_record, retrieved_at_utc=datetime(2026, 12, 13, tzinfo=timezone.utc)
    )
    assert converted.match_date == date(2024, 8, 1)
    assert converted.kickoff_utc is None
    assert converted.upstream_source == "Open source"
    assert converted.upstream_licence == "CC0"
    assert converted.source == "world_football_database_v1"


def test_wfd_conversion_rejects_naive_retrieval_timestamp(tmp_path):
    content = (
        "competition_id,competition_name,country,season,round,date,home_team,away_team,"
        "home_goals,away_goals,upstream_source,upstream_source_url,upstream_licence\n"
        "eng1,Example League,England,2024-25,1,2024-08-01,Home FC,Away FC,2,1,"
        "Open source,https://example.org/match,CC0\n"
    )
    path = tmp_path / "wfd-naive.csv"
    path.write_text(content, encoding="utf-8")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    source_record = WorldFootballDatabaseCsvAdapter(path, expected_sha256=digest).fetch_matches()[0]
    with pytest.raises(ValueError, match="timezone-aware"):
        from_wfd_record(source_record, retrieved_at_utc=datetime(2026, 12, 13))



def test_date_only_v2_record_is_blocked_from_kickoff_features():
    with pytest.raises(ValueError, match="date-only"):
        to_feature_match_record(record())


def test_timestamp_v2_record_bridges_to_existing_feature_contract():
    timestamped = record(
        kickoff_utc=datetime(2024, 8, 1, 15, 0, tzinfo=timezone.utc),
        date_precision="timestamp",
    )
    legacy = to_feature_match_record(timestamped)
    assert legacy.match_id == timestamped.match_id
    assert legacy.kickoff_utc == timestamped.kickoff_utc
    assert legacy.competition == timestamped.competition_name
    assert legacy.over_2_5 is True


def test_v2_round_trip_preserves_optional_source_row_number(tmp_path):
    original = record(source_row_number=17)
    path = tmp_path / "with-source-row.csv"

    write_v2_snapshot([original], path)
    loaded = read_v2_snapshot(path)[0]

    assert loaded.source_row_number == 17
    assert canonical_v2_sha256([original]) == canonical_v2_sha256([loaded])


def test_v2_rejects_invalid_source_row_number():
    with pytest.raises(ValueError, match="source_row_number"):
        record(source_row_number=1)


def test_v2_reader_accepts_legacy_snapshot_without_source_row_column(tmp_path):
    import csv

    original = record()
    current = tmp_path / "current.csv"
    legacy = tmp_path / "legacy.csv"
    write_v2_snapshot([original], current)
    with current.open("r", encoding="utf-8", newline="") as source:
        rows = list(csv.reader(source))
    with legacy.open("w", encoding="utf-8", newline="") as destination:
        writer = csv.writer(destination, lineterminator="\n")
        writer.writerow(rows[0][:-1])
        writer.writerow(rows[1][:-1])

    loaded = read_v2_snapshot(legacy)[0]

    assert loaded.source_row_number is None
    assert loaded.match_id == original.match_id
