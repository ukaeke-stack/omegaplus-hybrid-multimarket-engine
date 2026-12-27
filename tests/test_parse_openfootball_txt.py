import importlib.util
from pathlib import Path
import sys

PATH = Path(__file__).resolve().parents[1] / "scripts" / "parse_openfootball_txt.py"
SPEC = importlib.util.spec_from_file_location("parse_openfootball_txt", PATH)
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)


def test_full_date_and_awarded_score():
    text = """= Nigeria Premier League 2025/2026
▪ Matchday 1
Fri Aug 22 2025
  Remo Stars FC v Rivers United FC 1-1
Sun Aug 24 2025
  El-Kanemi Warriors FC v Bendel FC 2-0 [awarded]
"""
    _, rows = MODULE.parse_football_txt(text)
    assert len(rows) == 2
    assert rows[0].match_date == "2025-08-22"
    assert rows[0].raw_date == "Fri Aug 22 2025"
    assert rows[1].home_goals == 2


def test_shorthand_dates_and_local_time_without_timezone():
    text = """= Nigeria Premier League 2024/2025
▪ Matchday 1
23.08.
  16:00 Remo Stars FC v Rivers United FC 1-1 (0-0)
24.08.
  17:30 Enyimba FC v Kano Pillars FC 2-0 (1-0)
"""
    _, rows = MODULE.parse_football_txt(text)
    assert [x.match_date for x in rows] == ["2024-08-23", "2024-08-24"]
    assert rows[0].kickoff_local_time == "16:00"
    assert all(x.timezone is None for x in rows)


def test_season_year_rollover():
    text = """= Nigeria Premier League 2024/2025
29.12.
  16:00 Home FC v Away FC 1-0
12.01.
  16:00 Home FC v Away FC 0-0
"""
    _, rows = MODULE.parse_football_txt(text)
    assert [x.match_date for x in rows] == ["2024-12-29", "2025-01-12"]


def test_invalid_time_is_not_normalized():
    _, rows = MODULE.parse_football_txt(
        "= Nigeria Premier League 2024/2025\n23.08.\n  25:70 Home FC v Away FC 1-0\n"
    )
    assert rows[0].raw_time == "25:70"
    assert rows[0].kickoff_local_time is None


def test_profile_never_grants_strict_training_eligibility():
    _, rows = MODULE.parse_football_txt(
        "= Nigeria Premier League 2024/2025\n23.08.\n  16:00 Home FC v Away FC 1-0\n"
    )
    profile = MODULE.profile_matches(rows)
    assert profile["rows"] == 1
    assert profile["timezone_known_rows"] == 0
    assert profile["strict_training_eligible_rows"] == 0


def test_non_text_input_rejected():
    try:
        MODULE.parse_football_txt(None)
    except TypeError:
        pass
    else:
        raise AssertionError("expected TypeError")


def test_profile_counts_duplicate_and_conflicting_candidates_without_resolving_them():
    text = """= Nigeria Premier League 2024/2025
▪ Matchday 1
23.08.
  Home FC v Away FC 1-0
  Home FC v Away FC 1-0
▪ Matchday 2
24.08.
  Home FC v Away FC 2-0
  Home FC v Away FC 3-0
"""
    _, rows = MODULE.parse_football_txt(text)
    profile = MODULE.profile_matches(rows)
    assert profile["duplicate_candidate_groups"] == 2
    assert profile["duplicate_candidate_rows"] == 4
    assert profile["conflicting_duplicate_groups"] == 1
    assert profile["strict_training_eligible_rows"] == 0
