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


def test_parses_settled_results_and_retains_odds_sidecar(tmp_path):
    path = tmp_path / "E0.csv"
    digest = write_csv(path, [{
        "Div": "E0", "Date": "15/09/24", "Time": "16:30",
        "HomeTeam": "Home FC", "AwayTeam": "Away FC",
        "FTHG": "2", "FTAG": "1", "FTR": "H", "HTHG": "1",
        "HTAG": "0", "HS": "12", "B365H": "1.85",
        "B365D": "3.60", "B365A": "4.20", "B365>2.5": "1.95",
        "Avg>2.5": "1.91",
    }])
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
    write_csv(path, [{
        "Div": "E0", "Date": "15/09/24", "HomeTeam": "A",
        "AwayTeam": "B", "FTHG": "1", "FTAG": "0",
    }])
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        make_adapter(path, "0" * 64).fetch_matches()


def test_requires_explicit_competition_mapping(tmp_path):
    path = tmp_path / "E0.csv"
    digest = write_csv(path, [{
        "Div": "XX", "Date": "15/09/24", "HomeTeam": "A",
        "AwayTeam": "B", "FTHG": "1", "FTAG": "0",
    }])
    with pytest.raises(ValueError, match="no reviewed competition metadata"):
        make_adapter(path, digest).fetch_matches()


def test_rejects_result_code_conflicting_with_score(tmp_path):
    path = tmp_path / "E0.csv"
    digest = write_csv(path, [{
        "Div": "E0", "Date": "15/09/24", "HomeTeam": "A",
        "AwayTeam": "B", "FTHG": "2", "FTAG": "0", "FTR": "A",
    }])
    with pytest.raises(ValueError, match="FTR conflicts"):
        make_adapter(path, digest).fetch_matches()


def test_coordinator_callback_checks_registered_source_identity(tmp_path):
    path = tmp_path / "E0.csv"
    digest = write_csv(path, [{
        "Div": "E0", "Date": "15/09/24", "HomeTeam": "A",
        "AwayTeam": "B", "FTHG": "2", "FTAG": "0",
    }])
    callback = football_data_co_uk_adapter(make_adapter(path, digest))
    wrong = DataSource("other", "Other", "public_dataset", enabled=True)
    with pytest.raises(ValueError, match="requires source_id"):
        callback(wrong)
