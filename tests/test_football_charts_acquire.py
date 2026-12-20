import csv
import hashlib
import json
from datetime import datetime, timezone

import pytest

from omegaplus_engine.data import football_charts_acquire as fc


HEADER = list(fc.EXPECTED_COLUMNS)


def _row(**overrides):
    row = {
        "league": "eng1", "league_name": "Example League", "country": "England",
        "season": "2025-2026", "match_date": "2025-08-01", "time": "19:00",
        "kickoff_utc": "2025-08-01T18:00:00Z", "home_team": "Home FC",
        "away_team": "Away FC", "ht_result": "1:0", "ft_result": "2:1",
        "home_goals": "2", "away_goals": "1", "total_goals": "3",
        "result": "H", "first_goal_time": "12", "all_goal_times": "12,55,88",
    }
    row.update(overrides)
    return row


def _write_csv(path, rows):
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=HEADER, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def test_revision_is_immutable_and_not_main():
    assert len(fc.REVISION) == 40
    assert fc.REVISION != "main"
    assert fc.REVISION in fc.SOURCE_URL


def test_acquisition_pins_revision_hashes_bytes_and_refuses_overwrite(tmp_path, monkeypatch):
    payload = b"league,league_name,country\n"
    class Response:
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def read(self, size=-1):
            nonlocal payload
            chunk, payload = payload[:size], payload[size:]
            return chunk
    monkeypatch.setattr(fc.urllib.request, "urlopen", lambda *a, **k: Response())
    monkeypatch.setattr(fc, "EXPECTED_RAW_SHA256", hashlib.sha256(b"league,league_name,country\n").hexdigest())
    output = tmp_path / "raw.csv"
    manifest = fc.acquire(output)
    assert output.read_bytes() == b"league,league_name,country\n"
    assert manifest["raw_sha256"] == hashlib.sha256(output.read_bytes()).hexdigest()
    assert manifest["revision"] == fc.REVISION
    with pytest.raises(FileExistsError):
        fc.acquire(output)


def test_audit_reports_kickoff_and_publication_time_gap(tmp_path):
    source = tmp_path / "input.csv"
    _write_csv(source, [_row(), _row(kickoff_utc="")])
    report = fc.audit(source, tmp_path / "audit")
    assert report["row_count"] == 2
    assert report["kickoff_utc_valid"] == 1
    assert report["kickoff_utc_missing"] == 1
    assert report["result_publication_timestamp_field_count"] == 0
    assert report["strict_chronological_readiness"] is False
    assert report["training_eligibility"] == "not_approved"
    quarantine = (tmp_path / "audit.quarantine.jsonl").read_text()
    assert "missing_kickoff_utc" in quarantine


def test_audit_detects_score_and_goal_timing_conflicts(tmp_path):
    source = tmp_path / "input.csv"
    _write_csv(source, [_row(ft_result="4:1", all_goal_times="12,55")])
    report = fc.audit(source, tmp_path / "audit")
    assert "full_time_score_mismatch" in (tmp_path / "audit.quarantine.jsonl").read_text()
    assert report["goal_timing_count_mismatch"] == 1
    assert report["quarantined_rows"] == 1


def test_audit_detects_duplicate_identity_and_conflicting_score(tmp_path):
    source = tmp_path / "input.csv"
    _write_csv(source, [_row(), _row(ft_result="1:1", home_goals="1",
                                     away_goals="1", total_goals="2",
                                     result="D", all_goal_times="12,55")])
    report = fc.audit(source, tmp_path / "audit")
    assert report["duplicate_fixture_groups_or_rows"] == 1
    assert len(report["score_conflicts"]) == 1
    quarantined = [json.loads(line) for line in (tmp_path / "audit.quarantine.jsonl").read_text().splitlines()]
    assert [item["source_line"] for item in quarantined] == [2, 3]
    assert report["duplicate_fixture_rows_quarantined"] == 2


def test_audit_rejects_wrong_schema_without_quality_outputs(tmp_path):
    source = tmp_path / "input.csv"
    source.write_text("wrong,header\\n", encoding="utf-8")
    with pytest.raises(ValueError, match="header"):
        fc.audit(source, tmp_path / "audit")
    assert not (tmp_path / "audit.quality.json").exists()


def test_acquisition_rejects_unexpected_source_digest_and_cleans_partial(tmp_path, monkeypatch):
    payload = b"unexpected source bytes"
    class Response:
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def read(self, size=-1):
            nonlocal payload
            chunk, payload = payload[:size], payload[size:]
            return chunk
    monkeypatch.setattr(fc.urllib.request, "urlopen", lambda *a, **k: Response())
    monkeypatch.setattr(fc, "EXPECTED_RAW_SHA256", "0" * 64)
    output = tmp_path / "raw.csv"
    with pytest.raises(ValueError, match="SHA-256"):
        fc.acquire(output)
    assert not output.exists()
    assert not (tmp_path / "raw.csv.partial").exists()


def test_audit_distinguishes_missing_half_time_score_from_invalid_score(tmp_path):
    source = tmp_path / "input.csv"
    _write_csv(source, [_row(ht_result=""), _row(ht_result="3:0")])
    report = fc.audit(source, tmp_path / "audit")
    reasons = [json.loads(line)["reasons"] for line in (tmp_path / "audit.quarantine.jsonl").read_text().splitlines()]
    assert "missing_half_time_score" in reasons[0]
    assert "invalid_half_time_score" in reasons[1]
    assert report["quarantine_reason_counts"]["missing_half_time_score"] == 1
    assert report["quarantine_reason_counts"]["invalid_half_time_score"] == 1
