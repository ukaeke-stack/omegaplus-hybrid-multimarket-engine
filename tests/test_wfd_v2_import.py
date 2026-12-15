from datetime import datetime, timezone
import hashlib
import json

import pytest

from omegaplus_engine.data.wfd_v2_import import import_wfd_v2
from omegaplus_engine.data.schema_v2 import read_v2_snapshot


HEADER = (
    "competition_id,competition_name,country,season,round,date,home_team,away_team,"
    "home_goals,away_goals,upstream_source,upstream_source_url,upstream_licence\n"
)
ROWS = (
    "eng1,Example League,England,2024-25,1,2024-08-01,Home FC,Away FC,2,1,"
    "Open source,https://example.org/match,CC0-1.0\n"
    "eng1,Example League,England,2024-25,2,2024-08-08T19:30:00Z,Other FC,Visitors,0,0,"
    "Open source,https://example.org/match2,CC0-1.0\n"
)


def _run(tmp_path, content=HEADER + ROWS, **overrides):
    source = tmp_path / "wfd.csv"
    source.write_text(content, encoding="utf-8")
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    output = tmp_path / "canonical-v2.csv"
    args = dict(
        expected_sha256=digest,
        retrieved_at_utc=datetime(2026, 12, 15, tzinfo=timezone.utc),
        confirmed_dataset_license="CC BY 4.0",
    )
    args.update(overrides)
    return source, output, import_wfd_v2(source, output, **args)


def test_wfd_import_writes_canonical_v2_and_auditable_sidecars(tmp_path):
    _, output, manifest = _run(tmp_path)
    rows = read_v2_snapshot(output)
    assert len(rows) == 2
    assert rows[0].date_precision == "date"
    assert rows[0].kickoff_utc is None
    assert rows[1].date_precision == "timestamp"
    assert rows[1].kickoff_utc.isoformat() == "2024-08-08T19:30:00+00:00"
    assert rows[0].upstream_licence == "CC0-1.0"
    assert manifest["record_count"] == 2
    assert manifest["training_eligibility"] == "not_approved"
    assert (tmp_path / "canonical-v2.csv.manifest.json").is_file()
    assert (tmp_path / "canonical-v2.csv.quality.json").is_file()


def test_wfd_import_rejects_checksum_mismatch(tmp_path):
    source = tmp_path / "wfd.csv"
    source.write_text(HEADER + ROWS, encoding="utf-8")
    with pytest.raises(ValueError, match="SHA-256"):
        import_wfd_v2(
            source, tmp_path / "out.csv", expected_sha256="0" * 64,
            retrieved_at_utc=datetime(2026, 12, 15, tzinfo=timezone.utc),
            confirmed_dataset_license="CC BY 4.0",
        )


def test_wfd_import_rejects_unapproved_row_licence(tmp_path):
    bad = HEADER + (
        "eng1,Example League,England,2024-25,1,2024-08-01,Home FC,Away FC,2,1,"
        "Unknown source,https://example.org/match,UNKNOWN\n"
    )
    source = tmp_path / "wfd.csv"
    source.write_text(bad, encoding="utf-8")
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    with pytest.raises(ValueError, match="outside the reviewed CC0 allowlist"):
        import_wfd_v2(
            source, tmp_path / "out.csv", expected_sha256=digest,
            retrieved_at_utc=datetime(2026, 12, 15, tzinfo=timezone.utc),
            confirmed_dataset_license="CC BY 4.0",
        )


def test_wfd_import_requires_explicit_dataset_licence_confirmation(tmp_path):
    source = tmp_path / "wfd.csv"
    source.write_text(HEADER + ROWS, encoding="utf-8")
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    with pytest.raises(ValueError, match="exactly"):
        import_wfd_v2(
            source, tmp_path / "out.csv", expected_sha256=digest,
            retrieved_at_utc=datetime(2026, 12, 15, tzinfo=timezone.utc),
            confirmed_dataset_license="public",
        )


def test_wfd_import_refuses_to_overwrite_existing_artifact(tmp_path):
    source = tmp_path / "wfd.csv"
    source.write_text(HEADER + ROWS, encoding="utf-8")
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    output = tmp_path / "out.csv"
    output.write_text("preserve", encoding="utf-8")
    with pytest.raises(FileExistsError):
        import_wfd_v2(
            source, output, expected_sha256=digest,
            retrieved_at_utc=datetime(2026, 12, 15, tzinfo=timezone.utc),
            confirmed_dataset_license="CC BY 4.0",
        )
    assert output.read_text(encoding="utf-8") == "preserve"



def test_wfd_import_quarantines_blank_and_malformed_dates_without_losing_raw_rows(tmp_path):
    rows = (
        "eng1,Example League,England,2024-25,1,,Blank Date FC,Away FC,1,0,"
        "Open source,https://example.org/blank,CC0-1.0\n"
        "eng1,Example League,England,2024-25,2,not-a-date,Bad Date FC,Away FC,0,1,"
        "Open source,https://example.org/bad,CC0-1.0\n"
        "eng1,Example League,England,2024-25,3,2024-08-08,Valid FC,Away FC,2,1,"
        "Open source,https://example.org/valid,CC0-1.0\n"
    )
    _, output, manifest = _run(tmp_path, HEADER + rows)
    canonical = read_v2_snapshot(output)
    assert len(canonical) == 1
    assert canonical[0].match_date.isoformat() == "2024-08-08"
    assert manifest["accepted_rows"] == 1
    assert manifest["excluded_rows"] == 2
    quarantine = output.with_suffix(output.suffix + ".quarantine.jsonl")
    entries = [json.loads(line) for line in quarantine.read_text(encoding="utf-8").splitlines()]
    assert [entry["source_row_number"] for entry in entries] == [2, 3]
    assert entries[0]["raw_row"]["date"] == ""
    assert entries[1]["raw_row"]["date"] == "not-a-date"
    assert all(entry["reason"] for entry in entries)
    assert manifest["quarantine_sha256"] == hashlib.sha256(quarantine.read_bytes()).hexdigest()


def test_wfd_import_still_preserves_timezone_timestamp_and_date_precision(tmp_path):
    _, output, manifest = _run(tmp_path)
    records = read_v2_snapshot(output)
    assert records[0].date_precision == "date"
    assert records[0].kickoff_utc is None
    assert records[1].date_precision == "timestamp"
    assert records[1].kickoff_utc.isoformat() == "2024-08-08T19:30:00+00:00"
    assert manifest["accepted_rows"] == 2
    assert manifest["excluded_rows"] == 0
    assert output.with_suffix(output.suffix + ".quarantine.jsonl").read_text(encoding="utf-8") == ""


def test_wfd_import_retains_quarantine_when_every_row_has_invalid_date(tmp_path):
    rows = (
        "eng1,Example League,England,2024-25,1,,Blank Date FC,Away FC,1,0,"
        "Open source,https://example.org/blank,CC0-1.0\n"
        "eng1,Example League,England,2024-25,2,not-a-date,Bad Date FC,Away FC,0,1,"
        "Open source,https://example.org/bad,CC0-1.0\n"
    )
    _, output, manifest = _run(tmp_path, HEADER + rows)
    assert manifest["accepted_rows"] == 0
    assert manifest["quarantined_rows"] == 2
    assert not output.exists()
    assert manifest["canonical_output"] is None
    assert manifest["canonical_sha256"] is None
    quarantine = output.with_suffix(output.suffix + ".quarantine.jsonl")
    entries = [json.loads(line) for line in quarantine.read_text(encoding="utf-8").splitlines()]
    assert len(entries) == 2
    assert manifest["quarantine_sha256"] == hashlib.sha256(quarantine.read_bytes()).hexdigest()


def test_wfd_import_rejects_unapproved_licence_even_when_date_is_quarantined(tmp_path):
    rows = (
        "eng1,Example League,England,2024-25,1,not-a-date,Home FC,Away FC,1,0,"
        "Unknown source,https://example.org/match,UNKNOWN\n"
    )
    source = tmp_path / "wfd.csv"
    source.write_text(HEADER + rows, encoding="utf-8")
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    with pytest.raises(ValueError, match="outside the reviewed CC0 allowlist"):
        import_wfd_v2(
            source, tmp_path / "out.csv", expected_sha256=digest,
            retrieved_at_utc=datetime(2026, 12, 15, tzinfo=timezone.utc),
            confirmed_dataset_license="CC BY 4.0",
        )
    assert not (tmp_path / "out.csv").exists()



def test_wfd_quarantine_records_physical_line_after_multiline_csv_field(tmp_path):
    rows = (
        'eng1,Example League,England,2024-25,1,2024-08-01,Home FC,Away FC,1,0,'
        '"Open source\\nwith continuation",https://example.org/valid,CC0-1.0\\n'
        'eng1,Example League,England,2024-25,2,not-a-date,Bad Date FC,Away FC,0,1,'
        'Open source,https://example.org/bad,CC0-1.0\\n'
    )
    _, output, manifest = _run(tmp_path, HEADER + rows)
    assert manifest["accepted_rows"] == 1
    assert manifest["excluded_rows"] == 1
    quarantine = output.with_suffix(output.suffix + ".quarantine.jsonl")
    entry = json.loads(quarantine.read_text(encoding="utf-8").splitlines()[0])
    # Header is physical line 1; the accepted row spans lines 2-3;
    # the quarantined row therefore ends on physical line 4.
    assert entry["source_row_number"] == 4
