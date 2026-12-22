import importlib.util
from pathlib import Path

MODULE_PATH = Path(__file__).resolve().parents[1] / "scripts" / "parse_openfootball_txt.py"
SPEC = importlib.util.spec_from_file_location("parse_openfootball_txt", MODULE_PATH)
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
SPEC.loader.exec_module(MODULE)


def test_parses_explicit_dates_and_keeps_timezone_unknown():
    source = """= Nigeria Professional League 2025/2026
# Teams 20
▪ Matchday 1
Fri Aug 22 2025
  Remo Stars FC v Rivers United FC 1-1
Sun Aug 24 2025
  El-Kanemi Warriors FC v Bendel FC 2-0 [awarded]
"""
    title, rows = MODULE.parse_football_txt(source)
    assert title.endswith("2025/2026")
    assert len(rows) == 2
    assert rows[0].match_date == "2025-08-22"\n    assert rows[0].raw_date == "Fri Aug 22 2025"
    assert rows[0].kickoff_local_time is None
    assert rows[0].timezone is None
    assert rows[1].home_goals == 2
    assert rows[1].away_goals == 0


def test_parses_shorthand_dates_and_local_clock_without_claiming_timezone():
    source = """= Nigeria Premier League 2024/2025
▪ Matchday 1
23.08.
  16:00  Remo Stars FC v Rivers United FC 1-1 (0-0)
24.08.
  17:30  Enyimba FC v Kano Pillars FC 2-0 (1-0)
"""
    _, rows = MODULE.parse_football_txt(source)
    assert [row.match_date for row in rows] == ["2024-08-23", "2024-08-24"]
    assert rows[0].kickoff_local_time == "16:00"
    assert rows[1].kickoff_local_time == "17:30"
    assert all(row.timezone is None for row in rows)


def test_rolls_shorthand_season_dates_into_next_calendar_year():
    source = """= Nigeria Premier League 2024/2025
▪ Matchday 20
29.12.
  16:00  Home FC v Away FC 1-0
12.01.
  16:00  Home FC v Away FC 0-0
"""
    _, rows = MODULE.parse_football_txt(source)
    assert [row.match_date for row in rows] == ["2024-12-29", "2025-01-12"]


def test_invalid_clock_is_preserved_but_not_normalized():
    source = """= Nigeria Premier League 2024/2025
▪ Matchday 1
23.08.
  25:70  Home FC v Away FC 1-0
"""
    _, rows = MODULE.parse_football_txt(source)
    assert rows[0].raw_time == "25:70"
    assert rows[0].kickoff_local_time is None


def test_quality_profile_does_not_claim_strict_training_eligibility():
    _, rows = MODULE.parse_football_txt(
        "= Nigeria Premier League 2024/2025\n▪ Matchday 1\n23.08.\n"
        "  16:00  Home FC v Away FC 1-0\n"
    )
    profile = MODULE.profile_matches(rows)
    assert profile["rows"] == 1
    assert profile["dated_rows"] == 1
    assert profile["timed_rows"] == 1
    assert profile["timezone_known_rows"] == 0
    assert profile["strict_training_eligible_rows"] == 0


def test_rejects_non_text_input():
    try:
        MODULE.parse_football_txt(None)
    except TypeError as exc:
        assert "must be text" in str(exc)
    else:
        raise AssertionError("non-text input must be rejected")
