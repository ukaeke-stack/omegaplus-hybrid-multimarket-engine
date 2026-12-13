from datetime import date, datetime, timezone

import pytest

from omegaplus_engine.data.availability import ResultAvailability
from omegaplus_engine.data.result_versions import (
    audit_result_version_bundle,
    read_result_versions,
    result_versions_sha256,
    write_result_versions,
)
from omegaplus_engine.data.schema_v2 import CanonicalMatchV2, CanonicalResultVersion


NOW = datetime(2026, 12, 13, 12, tzinfo=timezone.utc)


def canonical(match_id="m1"):
    return CanonicalMatchV2(
        match_id=match_id,
        competition_id="league-1",
        competition_name="Example League",
        country="Example",
        season="2025",
        round=None,
        match_date=date(2025, 8, 1),
        kickoff_utc=datetime(2025, 8, 1, 15, tzinfo=timezone.utc),
        date_precision="timestamp",
        home_team="Home FC",
        away_team="Away FC",
        home_goals=2,
        away_goals=1,
        source="provider",
        retrieved_at_utc=NOW,
        upstream_source="Example source",
        upstream_source_url="https://example.org/match",
        upstream_licence="CC0",
    )


def availability(match_id="m1", version_id="v1"):
    return ResultAvailability(
        match_id=match_id,
        version_id=version_id,
        result_available_at_utc=datetime(2025, 8, 1, 17, tzinfo=timezone.utc),
        retrieved_at_utc=NOW,
        availability_method="archived_observation",
        evidence_ref=f"https://archive.example/{match_id}/{version_id}",
        provider="provider",
    )


def score(match_id="m1", version_id="v1", home=2, away=1):
    return CanonicalResultVersion(match_id, version_id, home, away)


def test_result_version_csv_round_trip_and_hash_are_deterministic(tmp_path):
    rows = [score("m2", "v1", 0, 0), score("m1", "v2", 3, 2)]
    path = tmp_path / "result-versions.csv"

    write_result_versions(rows, path)
    loaded = read_result_versions(path)

    assert loaded == tuple(sorted(rows, key=lambda row: (row.match_id, row.version_id)))
    assert result_versions_sha256(rows) == result_versions_sha256(loaded)


def test_result_version_reader_rejects_wrong_header(tmp_path):
    path = tmp_path / "wrong.csv"
    path.write_text("match_id,home_goals,away_goals\nm1,2,1\n", encoding="utf-8")

    with pytest.raises(ValueError, match="exact CSV header"):
        read_result_versions(path)


def test_result_version_writer_rejects_empty_and_duplicate_keys(tmp_path):
    with pytest.raises(ValueError, match="empty"):
        write_result_versions([], tmp_path / "empty.csv")
    with pytest.raises(ValueError, match="duplicate"):
        write_result_versions(
            [score(), score(home=4)],
            tmp_path / "duplicate.csv",
        )


def test_bundle_audit_accepts_exact_canonical_ledger_snapshot_join():
    audit = audit_result_version_bundle(
        [canonical()],
        [availability()],
        [score()],
    )

    assert audit.complete is True
    assert audit.canonical_fixture_count == 1
    assert audit.availability_version_count == 1
    assert audit.score_snapshot_count == 1
    assert audit.missing_score_snapshot_count == 0
    assert audit.orphan_score_snapshot_count == 0
    assert audit.unknown_fixture_count == 0
    assert len(audit.score_snapshot_sha256) == 64


def test_bundle_audit_fails_when_availability_version_has_no_score():
    with pytest.raises(ValueError, match="missing_score_snapshots=1"):
        audit_result_version_bundle([canonical()], [availability()], [])


def test_bundle_audit_fails_when_score_has_no_availability_evidence():
    with pytest.raises(ValueError, match="orphan_score_snapshots=1"):
        audit_result_version_bundle([canonical()], [], [score()])


def test_bundle_audit_fails_when_ledger_references_unknown_fixture():
    with pytest.raises(ValueError, match="unknown_fixtures=1"):
        audit_result_version_bundle(
            [canonical()],
            [availability("not-canonical", "v1")],
            [score("not-canonical", "v1")],
        )


def test_non_strict_audit_reports_gaps_without_hiding_them():
    audit = audit_result_version_bundle(
        [canonical()],
        [availability()],
        [],
        require_complete=False,
    )

    assert audit.complete is False
    assert audit.missing_score_snapshot_count == 1


def test_strict_bundle_audit_rejects_empty_evidence():
    with pytest.raises(ValueError, match="availability_versions=0"):
        audit_result_version_bundle([canonical()], [], [])
