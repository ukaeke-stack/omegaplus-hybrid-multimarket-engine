from omegaplus_engine.data.football_txt import parse_football_txt


def test_parse_football_txt_with_explicit_and_inherited_dates():
    source = """= Egypt | Premier League 2024/25

# Date       Wed Oct 30 2024 - Fri May 30 2025 (212d)

▪ Matchday 1
  Wed Oct 30 2024
    17:00  Haras El Hodood         v Smouha Sporting Club     1-3 (1-2)
    20:00  Tala'ea El Gaish SC     v Al Masry Club            0-2 (0-0)
  Thu Nov 7
    17:00  ZED FC                  v Al Ahly SC               0-1
    ENPPI                   v Pyramids FC
"""
    result = parse_football_txt(
        source, source_id="openfootball_world", source_path="africa/egypt/sample.txt"
    )
    assert result.competition == "Egypt | Premier League 2024/25"
    assert len(result.parsed_matches) == 3
    first = result.parsed_matches[0]
    assert first.kickoff_local == "2024-10-30T17:00"
    assert first.timezone_status == "unknown_source_local_timezone"
    assert first.half_time_home_goals == 1
    assert result.parsed_matches[2].kickoff_local == "2024-11-07T17:00"
    assert result.ignored_scoreless_or_unsettled_rows == 1


def test_parse_football_txt_nigeria_day_month_dates_without_time():
    source = """= Nigeria Professional League 2024/2025

# Date       Mon Jan 08 2024 - Tue Dec 31 2024 (358d)

▪ Matchday 1
  08.09.
    Abia Warriors FC           v Remo Stars FC            0-2 (0-0)
  09.09.
    Lobi Stars FC              v Akwa United FC           0-0
"""
    result = parse_football_txt(
        source, source_id="openfootball_world", source_path="africa/nigeria/sample.txt"
    )
    assert len(result.parsed_matches) == 2
    assert result.parsed_matches[0].kickoff_local == "2024-09-08"
    assert result.parsed_matches[0].kickoff_time_precision == "date"
    assert result.parsed_matches[1].kickoff_local == "2024-09-09"


def test_parse_football_txt_handles_year_rollover():
    source = """= Test League

# Date       Sun Oct 20 2024 - Tue Mar 04 2025 (135d)

  Tue Dec 31 2024
    Alpha FC v Beta FC 1-0
  Wed Jan 1
    Alpha FC v Gamma FC 2-1
"""
    result = parse_football_txt(
        source, source_id="openfootball_world", source_path="sample.txt"
    )
    assert [m.kickoff_local for m in result.parsed_matches] == [
        "2024-12-31",
        "2025-01-01",
    ]


def test_parse_football_txt_ignores_abandoned_and_postponed_rows():
    source = """= Test League

# Date       Mon Jan 01 2024 - Tue Dec 31 2024 (365d)

  Mon Jan 01 2024
    Alpha FC v Beta FC abd. [abandoned]
    Gamma FC v Delta FC ppd.
    Epsilon FC v Zeta FC 2-2
"""
    result = parse_football_txt(
        source, source_id="openfootball_world", source_path="sample.txt"
    )
    assert len(result.parsed_matches) == 1
    assert result.ignored_scoreless_or_unsettled_rows == 2


def test_parse_football_txt_rejects_missing_source_identity():
    import pytest

    with pytest.raises(ValueError, match="source_id and source_path"):
        parse_football_txt("= League", source_id="", source_path="sample.txt")
