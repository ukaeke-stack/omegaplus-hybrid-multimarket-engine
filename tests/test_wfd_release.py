from datetime import date, datetime, timezone

from omegaplus_engine.data.schema_v2 import CanonicalMatchV2
from omegaplus_engine.data.wfd_release import (
    audit_wfd_row_licences, build_wfd_release_manifest,
)


def _record(match_id, licence):
    return CanonicalMatchV2(
        match_id=match_id, competition_id="eng1", competition_name="League",
        country="England", season="2024-25", round=None,
        match_date=date(2024, 8, 1), kickoff_utc=None, date_precision="date",
        home_team="Home", away_team="Away", home_goals=1, away_goals=0,
        source="world_football_database_v1",
        retrieved_at_utc=datetime(2026, 12, 13, tzinfo=timezone.utc),
        upstream_source="Upstream", upstream_source_url="https://example.org/match",
        upstream_licence=licence,
    )


def test_row_licence_audit_is_conservative_by_default():
    records = [_record("one", "CC0"), _record("two", "Unknown terms")]
    audit = audit_wfd_row_licences(records)
    assert audit["licence_counts"] == {"CC0": 1, "Unknown terms": 1}
    assert audit["training_eligible_row_count"] == 0
    assert audit["training_review_required_row_count"] == 2


def test_row_licence_audit_requires_explicit_allowlist():
    records = [_record("one", "CC0"), _record("two", "Unknown terms")]
    audit = audit_wfd_row_licences(records, approved_training_licences=["cc0"])
    assert audit["training_eligible_row_count"] == 1
    assert audit["training_review_required_row_count"] == 1


def test_release_manifest_records_checksum_and_date_precision(tmp_path):
    source = tmp_path / "release.csv"
    source.write_text("fixture", encoding="utf-8")
    records = [_record("one", "CC0")]
    manifest = build_wfd_release_manifest(
        source, records, retrieved_at_utc=datetime(2026, 12, 13, tzinfo=timezone.utc)
    )
    assert manifest["source_sha256"]
    assert manifest["row_count"] == 1
    assert manifest["date_precision_counts"] == {"date": 1, "timestamp": 0}
    assert manifest["row_licence_audit"]["training_eligible_row_count"] == 0
