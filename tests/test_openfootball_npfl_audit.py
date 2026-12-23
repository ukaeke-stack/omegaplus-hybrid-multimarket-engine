import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.audit_openfootball_npfl import audit_directory, audit_file


def test_audit_file_counts_rows_and_keeps_date_precision(tmp_path: Path):
    source = tmp_path / "2025-26_ng1.txt"
    source.write_text(
        "= Nigeria Professional League 2025/2026\n"
        "# Matches 2\n"
        "  Fri Aug 22 2025\n"
        "           Remo Stars FC              v Rivers United FC           1-1\n"
        "  Sun Aug 24\n"
        "           El-Kanemi Warriors FC      v Bendel FC                  2-0\n",
        encoding="utf-8",
    )
    report = audit_file(source)
    assert report["declared_matches"] == 2
    assert report["parsed_matches"] == 2
    assert report["kickoff_time_rows"] == 0
    assert report["date_precision_rows"] == {
        "absolute_year": 1,
        "yearless_month_name": 1,
    }


def test_audit_directory_fails_closed_on_missing_availability(tmp_path: Path):
    source = tmp_path / "2024-25_ng1.txt"
    source.write_text(
        "# Matches 1\n"
        "  08.09.\n"
        "    16:00  Abia Warriors FC v Remo Stars FC 0-2 (0-0)\n",
        encoding="utf-8",
    )
    report = audit_directory(tmp_path, "deadbeef")
    assert report["files"] == 1
    assert report["parsed_match_rows"] == 1
    assert report["kickoff_time_rows"] == 1
    assert report["yearless_date_rows"] == 1
    assert report["strict_training_eligible_rows"] == 0
    assert report["source_commit"] == "deadbeef"


def test_malformed_match_like_line_is_reported(tmp_path: Path):
    source = tmp_path / "2003_ng1.txt"
    source.write_text(
        "# Matches 1\n"
        "  Sat Feb 1 2003\n"
        "           Home FC v Away FC 1-0 unexpected suffix\n",
        encoding="utf-8",
    )
    report = audit_file(source)
    assert report["parsed_matches"] == 0
    assert len(report["malformed_match_like_lines"]) == 1
