from datetime import date, datetime, timezone

import pytest

from omegaplus_engine.data.schema_v2 import CanonicalMatchV2, canonical_v2_sha256
from omegaplus_engine.data.verified_dataset import VerifiedDatasetSnapshot
from omegaplus_engine.data.persistent_snapshot import (
    load_verified_snapshot,
    persist_verified_snapshot,
)


def _refresh_manifest_checksum(payload):
    import hashlib
    import json

    canonical = json.dumps(
        payload["manifest"], sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    payload["manifest_sha256"] = hashlib.sha256(canonical.encode("utf-8")).hexdigest()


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


def test_loader_rejects_naive_manifest_creation_timestamp(tmp_path):
    import json

    path = tmp_path / "snapshot.json"
    persist_verified_snapshot(_snapshot(), path, approval_references={"licensed-source": "review-1"})
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["manifest"]["created_at_utc"] = "2026-01-03T00:00:00"
    _refresh_manifest_checksum(payload)
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="must include a timezone"):
        load_verified_snapshot(path)


def test_loader_rejects_reconciliation_manifest_missing_training_source(tmp_path):
    import json

    path = tmp_path / "snapshot.json"
    persist_verified_snapshot(_snapshot(), path, approval_references={"licensed-source": "review-1"})
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["manifest"]["reconciliation_sources"] = ["official", "other-source"]
    _refresh_manifest_checksum(payload)
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="reconciliation provenance"):
        load_verified_snapshot(path)


def test_loader_rejects_boolean_score_even_if_record_digest_is_recomputed(tmp_path):
    import hashlib
    import json

    path = tmp_path / "snapshot.json"
    persist_verified_snapshot(_snapshot(), path, approval_references={"licensed-source": "review-1"})
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["records"][0]["home_goals"] = True
    canonical_row = dict(payload["records"][0])
    canonical_row["home_goals"] = 1
    canonical_row["kickoff_utc"] = canonical_row["kickoff_utc"].replace("+00:00", "Z")
    canonical_row["retrieved_at_utc"] = canonical_row["retrieved_at_utc"].replace("+00:00", "Z")
    # The loader must reject the JSON type before accepting normalized values.
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="home_goals"):
        load_verified_snapshot(path)


def test_persist_rejects_snapshot_source_ids_not_matching_records(tmp_path):
    from dataclasses import replace

    snapshot = replace(_snapshot(), source_ids=("different-source",))
    with pytest.raises(ValueError, match="source identifiers"):
        persist_verified_snapshot(
            snapshot, tmp_path / "snapshot.json",
            approval_references={"different-source": "review-1"},
        )


def test_loader_rejects_non_object_json_root(tmp_path):
    path = tmp_path / "snapshot.json"
    path.write_text("[]", encoding="utf-8")
    with pytest.raises(ValueError, match="artifact version"):
        load_verified_snapshot(path)



def test_persist_rejects_noncanonical_record_order(tmp_path):
    from dataclasses import replace
    from datetime import timedelta

    original = _snapshot()
    first = original.records[0]
    second = replace(
        first, match_id="provider-2",
        kickoff_utc=first.kickoff_utc + timedelta(hours=1),
    )
    records = (second, first)
    snapshot = replace(
        original, records=records, record_count=2,
        content_sha256=canonical_v2_sha256(records),
    )
    with pytest.raises(ValueError, match="canonical kickoff order"):
        persist_verified_snapshot(
            snapshot, tmp_path / "snapshot.json",
            approval_references={"licensed-source": "review-1"},
        )


def test_loader_rejects_reordered_records_even_when_digest_is_order_independent(tmp_path):
    import json
    from dataclasses import replace
    from datetime import timedelta

    original = _snapshot()
    first = original.records[0]
    second = replace(
        first, match_id="provider-2",
        kickoff_utc=first.kickoff_utc + timedelta(hours=1),
    )
    ordered = tuple(sorted((first, second), key=lambda row: (row.kickoff_utc, row.source, row.match_id)))
    snapshot = replace(
        original, records=ordered, record_count=2,
        content_sha256=canonical_v2_sha256(ordered),
    )
    path = tmp_path / "snapshot.json"
    persist_verified_snapshot(snapshot, path, approval_references={"licensed-source": "review-1"})
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["records"].reverse()
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="canonical kickoff order"):
        load_verified_snapshot(path)



def test_loader_rejects_modified_approval_reference_without_manifest_checksum_update(tmp_path):
    import json

    path = tmp_path / "snapshot.json"
    persist_verified_snapshot(_snapshot(), path, approval_references={"licensed-source": "review-1"})
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["manifest"]["source_approval_references"]["licensed-source"] = "different-review"
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="manifest checksum"):
        load_verified_snapshot(path)


def test_loader_rejects_modified_reconciliation_reference_without_manifest_checksum_update(tmp_path):
    import json

    path = tmp_path / "snapshot.json"
    persist_verified_snapshot(_snapshot(), path, approval_references={"licensed-source": "review-1"})
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["manifest"]["reconciliation_reference_source"] = "untrusted-source"
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="manifest checksum"):
        load_verified_snapshot(path)



def test_loader_accepts_legacy_v1_snapshot_without_manifest_checksum(tmp_path):
    import json

    path = tmp_path / "snapshot.json"
    persist_verified_snapshot(_snapshot(), path, approval_references={"licensed-source": "review-1"})
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["artifact_version"] = "omegaplus-verified-dataset-artifact-v1"
    payload.pop("manifest_sha256")
    path.write_text(json.dumps(payload), encoding="utf-8")
    loaded, approvals = load_verified_snapshot(path)
    assert loaded.records == _snapshot().records
    assert approvals == {"licensed-source": "review-1"}
