from datetime import date, datetime, timezone

import pytest

from omegaplus_engine.data.schema_v2 import CanonicalMatchV2, canonical_v2_sha256
from omegaplus_engine.data.verified_dataset import VerifiedDatasetSnapshot
from omegaplus_engine.data.persistent_snapshot import (
    load_verified_snapshot,
    persist_verified_snapshot,
)


def _snapshot():
    row = CanonicalMatchV2(
        match_id="provider-1", competition_id="league-1",
        competition_name="Test League", country="Test", season="2026",
        round=None, match_date=date(2026, 1, 2),
        kickoff_utc=datetime(2026, 1, 2, 15, tzinfo=timezone.utc),
        date_precision="timestamp", home_team="Home", away_team="Away",
        home_goals=2, away_goals=1, source="licensed-source",
        retrieved_at_utc=datetime(2026, 1, 3, tzinfo=timezone.utc),
        upstream_source="Provider", upstream_source_url="https://example.test/match/1",
        upstream_licence="contract-v1",
    )
    return VerifiedDatasetSnapshot(
        schema_version="verified-training-snapshot-v1",
        created_at_utc="2026-01-03T00:00:00Z", records=(row,), record_count=1,
        source_ids=("licensed-source",), content_sha256=canonical_v2_sha256((row,)),
        reconciliation_reference_source="official", reconciliation_sources=("official", "licensed-source"),
    )


def test_round_trip_preserves_records_and_approval_provenance(tmp_path):
    path = tmp_path / "snapshot.json"
    persist_verified_snapshot(_snapshot(), path, approval_references={"licensed-source": "licence-review-2026-01"})
    loaded, approvals = load_verified_snapshot(path)
    assert loaded.content_sha256 == _snapshot().content_sha256
    assert loaded.records == _snapshot().records
    assert approvals == {"licensed-source": "licence-review-2026-01"}


def test_persistence_is_create_only(tmp_path):
    path = tmp_path / "snapshot.json"
    snapshot = _snapshot()
    persist_verified_snapshot(snapshot, path, approval_references={"licensed-source": "review-1"})
    with pytest.raises(FileExistsError):
        persist_verified_snapshot(snapshot, path, approval_references={"licensed-source": "review-1"})


def test_missing_approval_reference_is_rejected(tmp_path):
    with pytest.raises(ValueError, match="explicit approval reference"):
        persist_verified_snapshot(_snapshot(), tmp_path / "snapshot.json", approval_references={})


def test_tampered_record_is_rejected(tmp_path):
    path = tmp_path / "snapshot.json"
    persist_verified_snapshot(_snapshot(), path, approval_references={"licensed-source": "review-1"})
    content = path.read_text(encoding="utf-8").replace('"home_goals":2', '"home_goals":3')
    path.write_text(content, encoding="utf-8")
    with pytest.raises(ValueError, match="digest"):
        load_verified_snapshot(path)


def test_incomplete_artifact_is_rejected(tmp_path):
    path = tmp_path / "snapshot.json"
    path.write_text('{"artifact_version":"omegaplus-verified-dataset-artifact-v1","records":[]}', encoding="utf-8")
    with pytest.raises(ValueError, match="incomplete"):
        load_verified_snapshot(path)
