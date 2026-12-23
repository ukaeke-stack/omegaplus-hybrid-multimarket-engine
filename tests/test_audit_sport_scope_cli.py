import json
import sqlite3
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "audit_sport_scope_schema.py"


def test_cli_supports_uri_reserved_characters_and_strict_mode(tmp_path):
    database = tmp_path / "sport scope?audit.sqlite"
    with sqlite3.connect(database) as connection:
        connection.execute(
            "CREATE TABLE match_observations "
            "(observation_id INTEGER PRIMARY KEY, match_id TEXT NOT NULL)"
        )
        connection.execute(
            "INSERT INTO match_observations (match_id) VALUES ('legacy-match')"
        )

    ordinary = subprocess.run(
        [sys.executable, str(SCRIPT), str(database)],
        cwd=ROOT, capture_output=True, text=True, check=False,
    )
    assert ordinary.returncode == 0, ordinary.stderr
    report = json.loads(ordinary.stdout)
    assert report["legacy_unscoped_tables"] == ["match_observations"]

    strict = subprocess.run(
        [sys.executable, str(SCRIPT), str(database), "--strict"],
        cwd=ROOT, capture_output=True, text=True, check=False,
    )
    assert strict.returncode == 1, strict.stderr
    strict_report = json.loads(strict.stdout)
    assert strict_report["legacy_unscoped_tables"] == ["match_observations"]

    # The audit is observational only; the legacy row and schema remain unchanged.
    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT match_id FROM match_observations"
        ).fetchall() == [("legacy-match",)]


def test_cli_strict_mode_rejects_unknown_registered_sport_id(tmp_path):
    database = tmp_path / "unknown-sport.sqlite"
    with sqlite3.connect(database) as connection:
        connection.execute(
            "CREATE TABLE event_observations "
            "(event_id TEXT PRIMARY KEY, sport_id TEXT NOT NULL)"
        )
        connection.execute(
            "INSERT INTO event_observations VALUES ('event-1', 'football')"
        )
        connection.execute(
            "INSERT INTO event_observations VALUES ('event-2', 'unregistered_sport')"
        )

    result = subprocess.run(
        [sys.executable, str(SCRIPT), str(database), "--strict"],
        cwd=ROOT, capture_output=True, text=True, check=False,
    )

    assert result.returncode == 1, result.stderr
    report = json.loads(result.stdout)
    assert report["incomplete_sport_scope_tables"] == ["event_observations"]
    assert report["tables"][0]["invalid_sport_ids"] == ["unregistered_sport"]


def test_cli_strict_mode_rejects_football_default_scope(tmp_path):
    database = tmp_path / "football-default.sqlite"
    with sqlite3.connect(database) as connection:
        connection.execute(
            "CREATE TABLE fixture_observations "
            "(fixture_id TEXT PRIMARY KEY, sport_id TEXT NOT NULL DEFAULT 'football')"
        )
        connection.execute(
            "INSERT INTO fixture_observations (fixture_id) VALUES ('fixture-1')"
        )

    ordinary = subprocess.run(
        [sys.executable, str(SCRIPT), str(database)],
        cwd=ROOT, capture_output=True, text=True, check=False,
    )
    assert ordinary.returncode == 0, ordinary.stderr
    report = json.loads(ordinary.stdout)
    assert report["football_default_tables"] == ["fixture_observations"]

    strict = subprocess.run(
        [sys.executable, str(SCRIPT), str(database), "--strict"],
        cwd=ROOT, capture_output=True, text=True, check=False,
    )
    assert strict.returncode == 1, strict.stderr
    strict_report = json.loads(strict.stdout)
    assert strict_report["football_default_tables"] == ["fixture_observations"]
