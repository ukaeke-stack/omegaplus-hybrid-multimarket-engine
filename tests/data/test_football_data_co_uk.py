import csv
import hashlib
from datetime import datetime, timezone

import pytest

from omegaplus_engine.data.football_data_co_uk import (
    FootballDataCoUkCsvAdapter,
    football_data_co_uk_adapter,
)
from omegaplus_engine.data.source_registry import DataSource


META = {
    "E0": {
        "competition_id": "eng1",
        "competition_name": "Premier League",
        "country": "England",
        "season": "2024-25",
    }
}


def write_csv(path, rows, fields=None):
    fields = fields or [
        "Div", "Date", "Time", "HomeTeam", "AwayTeam", "FTHG", "FTAG",
        "FTR", "HTHG", "HTAG", "HS", "B365H", "B365D", "B365A",
        "B365>2.5", "Avg>2.5",
    ]
    with path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    return hashlib.sha256(path.read_bytes()).hexdigest()


def make_adapter(path, digest):
    return FootballDataCoUkCsvAdapter(
        path,
        expected_sha256=digest,
        competition_metadata=META,
        retrieved_at_utc=datetime(2026, 12, 15, tzinfo=timezone.utc),
        upstream_source_url="https://www.football-data.co.uk/mmz4251/2425/E0.csv",
        upstream_licence="terms review pending",
    )


def settled_row(**overrides):
    row = {
        "Div": "E0", "Date": "15/09/24", "Time": "16:30",
        "HomeTeam": "Home FC", "AwayTeam": "Away FC",
        "FTHG": "2", "FTAG": "1", "FTR": "H", "HTHG": "1",
        "HTAG": "0", "HS": "12", "B365H": "1.85",
        "B365D": "3.60", "B365A": "4.20", "B365>2.5": "1.95",
        "Avg>2.5": "1.91",
    }
    row.update(overrides)
    return row


def test_parses_settled_results_and_retains_odds_sidecar(tmp_path):
    path = tmp_path / "E0.csv"
    digest = write_csv(path, [settled_row()])
    adapter = make_adapter(path, digest)
    matches = adapter.fetch_matches()
    assert len(matches) == 1
    assert matches[0].match_date.isoformat() == "2024-09-15"
    assert matches[0].date_precision == "date"
    assert matches[0].kickoff_utc is None
    sidecar = adapter.odds_sidecar_records()[0]
    assert sidecar["kickoff_local"] == "16:30"
    assert sidecar["odds"]["B365>2.5"] == "1.95"
    assert sidecar["statistics"]["HS"] == 12


def test_rejects_checksum_mismatch(tmp_path):
    path = tmp_path / "E0.csv"
    write_csv(path, [settled_row()])
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        make_adapter(path, "0" * 64).fetch_matches()


def test_requires_explicit_competition_mapping(tmp_path):
    path = tmp_path / "E0.csv"
    digest = write_csv(path, [settled_row(Div="XX")])
    with pytest.raises(ValueError, match="no reviewed competition metadata"):
        make_adapter(path, digest).fetch_matches()


def test_rejects_result_code_conflicting_with_score(tmp_path):
    path = tmp_path / "E0.csv"
    digest = write_csv(path, [settled_row(FTR="A")])
    with pytest.raises(ValueError, match="FTR conflicts"):
        make_adapter(path, digest).fetch_matches()


@pytest.mark.parametrize("odds", ["nan", "inf", "-inf", "1.0", "0", "not-a-price"])
def test_rejects_non_finite_or_invalid_decimal_odds(tmp_path, odds):
    path = tmp_path / "E0.csv"
    digest = write_csv(path, [settled_row(B365H=odds)])
    with pytest.raises(ValueError, match="finite decimal odds"):
        make_adapter(path, digest).fetch_matches()


def test_requires_both_half_time_score_values(tmp_path):
    path = tmp_path / "E0.csv"
    digest = write_csv(path, [settled_row(HTAG="")])
    with pytest.raises(ValueError, match="must either both be present"):
        make_adapter(path, digest).fetch_matches()


def test_rejects_half_time_score_above_full_time_score(tmp_path):
    path = tmp_path / "E0.csv"
    digest = write_csv(path, [settled_row(HTHG="3")])
    with pytest.raises(ValueError, match="half-time score cannot exceed"):
        make_adapter(path, digest).fetch_matches()


def test_rejects_duplicate_header_columns(tmp_path):
    path = tmp_path / "E0.csv"
    path.write_text(
        "Div,Date,HomeTeam,AwayTeam,FTHG,FTAG,FTHG\nE0,15/09/24,A,B,1,0,1\n",
        encoding="utf-8",
    )
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    with pytest.raises(ValueError, match="duplicate column names"):
        make_adapter(path, digest).fetch_matches()


def test_rejects_extra_csv_values_without_silently_dropping_them(tmp_path):
    path = tmp_path / "E0.csv"
    path.write_text(
        "Div,Date,HomeTeam,AwayTeam,FTHG,FTAG\nE0,15/09/24,A,B,1,0,unexpected\n",
        encoding="utf-8",
    )
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    with pytest.raises(ValueError, match="more values than the header"):
        make_adapter(path, digest).fetch_matches()


def test_coordinator_callback_checks_registered_source_identity(tmp_path):
    path = tmp_path / "E0.csv"
    digest = write_csv(path, [settled_row()])
    callback = football_data_co_uk_adapter(make_adapter(path, digest))
    wrong = DataSource("other", "Other", "public_dataset", enabled=True)
    with pytest.raises(ValueError, match="requires source_id"):
        callback(wrong)
