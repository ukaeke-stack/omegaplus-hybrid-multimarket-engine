from datetime import date, datetime, timezone
import csv
import hashlib
import json

import pytest

from omegaplus_engine.data.schema_v2 import CanonicalMatchV2, read_v2_snapshot, write_v2_snapshot
from omegaplus_engine.data.wfd_adjudications import apply_wfd_adjudications


MATCH_ID = "wfd-v1.0.0-r103850-745f71010c2fe5dd"
LEDGER_HEADER = (
    "match_id", "field", "original_value", "corrected_value", "reason",
    "evidence_url", "adjudication_status",
)


def _record():
    return CanonicalMatchV2(
        match_id=MATCH_ID,
        competition_id="comp-italian-serie-b",
        competition_name="Italian Serie B",
        country="Italy",
        season="2017-18",
        round="Matchday 22",
        match_date=date(2017, 1, 21),
        kickoff_utc=None,
        date_precision="date",
        home_team="Brescia Calcio",
        away_team="US Avellino",
        home_goals=2,
        away_goals=3,
        source="world_football_database_v1",
        retrieved_at_utc=datetime(2026, 12, 15, tzinfo=timezone.utc),
        upstream_source="openfootball/italy",
        upstream_source_url="https://github.com/openfootball/italy",
        upstream_licence="CC0-1.0",
    )


def _write_ledger(path, *, original="2017-01-21", corrected="2018-01-21"):
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(LEDGER_HEADER)
        writer.writerow((
            MATCH_ID, "match_date", original, corrected,
            "Verified 2017-18 season schedule date",
            "https://openfootball.github.io/italy/2017-18_2-serieb.html",
            "verified_overlay_pending",
        ))


def test_adjudication_applies_verified_date_as_separate_snapshot(tmp_path):
    source = tmp_path / "canonical.csv"
    output = tmp_path / "research-corrected.csv"
    ledger = tmp_path / "adjudications.csv"
    write_v2_snapshot([_record()], source)
    original_bytes = source.read_bytes()
    _write_ledger(ledger)

    manifest = apply_wfd_adjudications(source, ledger, output)

    corrected = read_v2_snapshot(output)
    assert corrected[0].match_date == date(2018, 1, 21)
    assert corrected[0].date_precision == "date"
    assert corrected[0].kickoff_utc is None
    assert source.read_bytes() == original_bytes
    assert manifest["source_canonical_sha256"] == hashlib.sha256(original_bytes).hexdigest()
    assert manifest["adjudications_sha256"] == hashlib.sha256(ledger.read_bytes()).hexdigest()
    assert manifest["applied_adjudications"][0]["status"] == "applied_to_research_overlay"
    assert manifest["training_eligibility"] == "not_approved"
    assert json.loads(output.with_suffix(".csv.manifest.json").read_text())["record_count"] == 1


def test_adjudication_rejects_original_value_mismatch_without_output(tmp_path):
    source = tmp_path / "canonical.csv"
    output = tmp_path / "research-corrected.csv"
    ledger = tmp_path / "adjudications.csv"
    write_v2_snapshot([_record()], source)
    _write_ledger(ledger, original="2017-01-20")
    with pytest.raises(ValueError, match="original_value mismatch"):
        apply_wfd_adjudications(source, ledger, output)
    assert not output.exists()


def test_adjudication_rejects_unverified_or_non_https_evidence(tmp_path):
    source = tmp_path / "canonical.csv"
    output = tmp_path / "research-corrected.csv"
    ledger = tmp_path / "adjudications.csv"
    write_v2_snapshot([_record()], source)
    with ledger.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(LEDGER_HEADER)
        writer.writerow((MATCH_ID, "match_date", "2017-01-21", "2018-01-21",
                         "Reason", "http://example.org/source", "verified_overlay_pending"))
    with pytest.raises(ValueError, match="must use HTTPS"):
        apply_wfd_adjudications(source, ledger, output)
    assert not output.exists()


def test_adjudication_refuses_to_overwrite_outputs(tmp_path):
    source = tmp_path / "canonical.csv"
    output = tmp_path / "research-corrected.csv"
    ledger = tmp_path / "adjudications.csv"
    write_v2_snapshot([_record()], source)
    _write_ledger(ledger)
    output.write_text("preserve", encoding="utf-8")
    with pytest.raises(FileExistsError):
        apply_wfd_adjudications(source, ledger, output)
    assert output.read_text(encoding="utf-8") == "preserve"


def test_adjudication_can_fail_closed_when_conflicting_groups_remain(tmp_path):
    from dataclasses import replace

    source = tmp_path / "canonical.csv"
    output = tmp_path / "research-corrected.csv"
    ledger = tmp_path / "adjudications.csv"
    base = _record()
    remaining_a = replace(
        base, match_id="wfd-other-a", season="2016-17",
        home_goals=0, away_goals=2,
    )
    remaining_b = replace(
        base, match_id="wfd-other-b", season="2016-17",
        home_goals=1, away_goals=1,
    )
    write_v2_snapshot([base, remaining_a, remaining_b], source)
    _write_ledger(ledger)

    with pytest.raises(ValueError, match="still contains score-conflicting"):
        apply_wfd_adjudications(
            source, ledger, output, require_no_score_conflicts=True
        )
    assert not output.exists()
    assert not output.with_suffix(".csv.manifest.json").exists()
