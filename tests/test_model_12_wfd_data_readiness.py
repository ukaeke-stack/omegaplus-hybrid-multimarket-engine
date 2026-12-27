import csv
import hashlib
import json
from pathlib import Path
import runpy

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "audit_model_12_wfd_data_readiness.py"
MODULE = runpy.run_path(str(SCRIPT), run_name="model_12_audit_test")


def _write_inputs(tmp_path, rows, *, publication_column=False):
    fields = [
        "match_id", "competition_id", "season", "match_date", "kickoff_utc",
        "date_precision", "home_team", "away_team", "home_goals", "away_goals",
        "upstream_source", "upstream_source_url", "upstream_licence", "retrieved_at_utc",
    ]
    if publication_column:
        fields.append("result_published_at_utc")
    csv_path = tmp_path / "canonical.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    manifest_path = tmp_path / "source-manifest.json"
    manifest_path.write_text(json.dumps({
        "archive_sha256": "b" * 64,
        "dataset_version": "1.0.0",
        "revision": "pinned-revision",
    }), encoding="utf-8")
    return csv_path, manifest_path, hashlib.sha256(csv_path.read_bytes()).hexdigest()


def _row(match_id="m1"):
    return {
        "match_id": match_id, "competition_id": "league-x", "season": "2024-25",
        "match_date": "2024-08-01", "kickoff_utc": "",
        "date_precision": "date", "home_team": "Home", "away_team": "Away",
        "home_goals": "2", "away_goals": "1", "upstream_source": "Source",
        "upstream_source_url": "https://example.org/match", "upstream_licence": "CC0-1.0",
        "retrieved_at_utc": "2026-12-15T12:00:00Z",
    }


def test_date_only_records_without_publication_time_are_not_strictly_eligible(tmp_path):
    csv_path, manifest_path, digest = _write_inputs(tmp_path, [_row()])
    report = MODULE["build_report"](
        csv_path, expected_canonical_sha256=digest, source_manifest_path=manifest_path,
        expected_source_release_sha256="b" * 64, approved_training_licences=["CC0-1.0"],
    )
    assert report["analysis_schema"] == "model-12-wfd-data-readiness-v2"
    assert report["eligibility"]["strict_eligible_records"] == 0
    assert report["eligibility"]["primary_exclusion_reason_counts"]["missing_or_invalid_result_publication_timestamp"] == 1
    assert report["eligibility"]["reason_counts_overlapping"]["date_only_no_kickoff_order"] == 1
    assert report["eligibility"]["reason_counts_overlapping"]["missing_or_invalid_result_publication_timestamp"] == 1
    assert report["schema_readiness"]["result_publication_timestamp_column_present"] is False
    assert report["scientific_status"]["chronological_validation_performed"] is False


def test_timestamped_and_published_record_can_pass_data_gates(tmp_path):
    row = _row()
    row.update({
        "kickoff_utc": "2024-08-01T15:00:00Z",
        "date_precision": "timestamp",
        "result_published_at_utc": "2024-08-01T17:05:00Z",
    })
    csv_path, manifest_path, digest = _write_inputs(tmp_path, [row], publication_column=True)
    report = MODULE["build_report"](
        csv_path, expected_canonical_sha256=digest, source_manifest_path=manifest_path,
        expected_source_release_sha256="b" * 64, approved_training_licences=["CC0-1.0"],
    )
    assert report["eligibility"]["strict_eligible_records"] == 1


def test_unapproved_licence_and_conflicting_fixture_are_excluded(tmp_path):
    first = _row("m1")
    first.update({"kickoff_utc": "2024-08-01T15:00:00Z", "date_precision": "timestamp",
                  "result_published_at_utc": "2024-08-01T17:05:00Z",
                  "upstream_licence": "Unknown"})
    second = dict(first, match_id="m2", home_goals="0", away_goals="3")
    csv_path, manifest_path, digest = _write_inputs(
        tmp_path, [first, second], publication_column=True
    )
    report = MODULE["build_report"](
        csv_path, expected_canonical_sha256=digest, source_manifest_path=manifest_path,
        expected_source_release_sha256="b" * 64, approved_training_licences=["CC0-1.0"],
    )
    assert report["eligibility"]["strict_eligible_records"] == 0
    assert report["integrity"]["duplicate_fixture_identity_records"] == 2
    assert report["integrity"]["conflicting_duplicate_fixture_groups"][0]["distinct_scorelines"] == [["0", "3"], ["2", "1"]]




def test_same_date_same_teams_in_different_seasons_are_not_duplicate_fixtures(tmp_path):
    first = _row("season-2016")
    first.update({
        "season": "2016-17",
        "match_date": "2017-01-21",
        "home_team": "Brescia Calcio",
        "away_team": "US Avellino",
        "home_goals": "0",
        "away_goals": "2",
    })
    second = dict(first)
    second.update({
        "match_id": "season-2017",
        "season": "2017-18",
        "home_goals": "2",
        "away_goals": "3",
    })
    csv_path, manifest_path, digest = _write_inputs(
        tmp_path, [first, second], publication_column=True
    )
    report = MODULE["build_report"](
        csv_path, expected_canonical_sha256=digest, source_manifest_path=manifest_path,
        expected_source_release_sha256="b" * 64, approved_training_licences=["CC0-1.0"],
    )
    integrity = report["integrity"]
    assert integrity["duplicate_fixture_identity_records"] == 0
    assert integrity["conflicting_duplicate_fixture_groups"] == []
    assert integrity["cross_season_fixture_date_collision_records"] == 2
    collision = integrity["cross_season_fixture_date_collision_groups"][0]
    assert collision["seasons"] == ["2016-17", "2017-18"]
    assert collision["scorelines"] == [("0", "2"), ("2", "3")]
    assert report["eligibility"]["reason_counts_overlapping"]["cross_season_fixture_date_collision"] == 2


def test_source_and_canonical_checksums_are_enforced(tmp_path):
    csv_path, manifest_path, digest = _write_inputs(tmp_path, [_row()])
    with __import__("pytest").raises(ValueError, match="canonical snapshot SHA-256"):
        MODULE["build_report"](
            csv_path, expected_canonical_sha256="0" * 64, source_manifest_path=manifest_path,
            expected_source_release_sha256="b" * 64, approved_training_licences=["CC0-1.0"],
        )
    with __import__("pytest").raises(ValueError, match="source archive SHA-256"):
        MODULE["build_report"](
            csv_path, expected_canonical_sha256=digest, source_manifest_path=manifest_path,
            expected_source_release_sha256="0" * 64, approved_training_licences=["CC0-1.0"],
        )
