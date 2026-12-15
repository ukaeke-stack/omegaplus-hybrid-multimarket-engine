import hashlib

import pytest

from omegaplus_engine.data.adapters_wfd import WorldFootballDatabaseCsvAdapter


HEADER = (
    "competition_id,competition_name,country,season,round,date,home_team,away_team,"
    "home_goals,away_goals,upstream_source,upstream_source_url,upstream_licence\n"
)
ROWS = (
    "eng1,Example League,England,2024-25,1,2024-08-01,Home FC,Away FC,2,1,"
    "Open source,https://example.org/match,CC0\n"
    "eng1,Example League,England,2024-25,2,2024-08-08T19:30:00Z,Home FC,Away FC,1,1,"
    "Open source,https://example.org/match2,CC0\n"
)


def _adapter(tmp_path, content=HEADER + ROWS):
    path = tmp_path / "wfd.csv"
    path.write_text(content, encoding="utf-8")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    return path, WorldFootballDatabaseCsvAdapter(path, expected_sha256=digest)


def test_wfd_adapter_preserves_date_precision_and_row_provenance(tmp_path):
    _, adapter = _adapter(tmp_path)
    rows = adapter.fetch_matches()
    assert rows[0].match_date.isoformat() == "2024-08-01"
    assert rows[0].kickoff_utc is None
    assert rows[0].date_precision == "date"
    assert rows[1].kickoff_utc.isoformat() == "2024-08-08T19:30:00+00:00"
    assert rows[1].date_precision == "timestamp"
    assert rows[0].upstream_source == "Open source"
    assert rows[0].upstream_licence == "CC0"
    assert rows[0].upstream_source_url == "https://example.org/match"


def test_wfd_adapter_checks_release_checksum_before_reading(tmp_path):
    path, _ = _adapter(tmp_path)
    adapter = WorldFootballDatabaseCsvAdapter(path, expected_sha256="0" * 64)
    with pytest.raises(ValueError, match="SHA-256"):
        adapter.fetch_matches()


def test_wfd_adapter_keeps_identical_duplicate_rows_distinct(tmp_path):
    row = ROWS.splitlines(keepends=True)[0]
    _, adapter = _adapter(tmp_path, HEADER + row + row)
    rows = adapter.fetch_matches()
    assert len(rows) == 2
    assert rows[0].match_id != rows[1].match_id
    assert rows[0].source_row_number != rows[1].source_row_number


def test_wfd_adapter_rejects_naive_timestamp(tmp_path):
    bad = HEADER + (
        "eng1,Example League,England,2024-25,1,2024-08-01T19:30:00,Home FC,Away FC,2,1,"
        "Open source,https://example.org/match,CC0\n"
    )
    _, adapter = _adapter(tmp_path, bad)
    with pytest.raises(ValueError, match="timezone"):
        adapter.fetch_matches()


def test_wfd_adapter_rejects_missing_row_level_license(tmp_path):
    bad = HEADER + (
        "eng1,Example League,England,2024-25,1,2024-08-01,Home FC,Away FC,2,1,"
        "Open source,https://example.org/match,\n"
    )
    _, adapter = _adapter(tmp_path, bad)
    with pytest.raises(ValueError, match="upstream_licence"):
        adapter.fetch_matches()

def test_wfd_adapter_preserves_rows_with_blank_dates_as_unknown(tmp_path):
    undated = (
        "eng1,Example League,England,2024-25,3,,Home FC,Away FC,2,1,"
        "Open source,https://example.org/undated,CC0\\n"
    )
    dated = (
        "eng1,Example League,England,2024-25,4,2024-08-15,Home FC,Away FC,1,0,"
        "Open source,https://example.org/dated,CC0\\n"
    )
    _, adapter = _adapter(tmp_path, HEADER + undated + dated)

    rows = adapter.fetch_matches()

    assert len(rows) == 2
    assert rows[0].match_date is None
    assert rows[0].kickoff_utc is None
    assert rows[0].date_precision == "unknown"
    assert rows[0].source_row_number == 2
    assert rows[0].upstream_source_url == "https://example.org/undated"
    assert rows[0].match_id.startswith("wfd-v1.0.0-r2-")
    assert rows[1].match_date.isoformat() == "2024-08-15"
    assert rows[1].date_precision == "date"


def test_wfd_adapter_treats_whitespace_only_date_as_unknown(tmp_path):
    undated = (
        "eng1,Example League,England,2024-25,3,   ,Home FC,Away FC,2,1,"
        "Open source,https://example.org/undated,CC0\\n"
    )
    _, adapter = _adapter(tmp_path, HEADER + undated)

    [record] = adapter.fetch_matches()

    assert record.match_date is None
    assert record.kickoff_utc is None
    assert record.date_precision == "unknown"
