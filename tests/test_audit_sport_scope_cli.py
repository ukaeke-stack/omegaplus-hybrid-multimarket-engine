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
