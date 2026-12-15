from datetime import date, datetime, timezone

import pytest

from omegaplus_engine.data.ingestion_coordinator import ingest_registered_source
from omegaplus_engine.data.schema_v2 import CanonicalMatchV2
from omegaplus_engine.data.source_registry import DataSource


def source(**overrides):
    values = {
        "source_id": "openfootball_world",
        "provider_name": "OpenFootball World",
        "source_type": "public_dataset",
        "enabled": True,
    }
    values.update(overrides)
    return DataSource(**values)


def record(source_id="openfootball_world", match_id="m-1"):
    return CanonicalMatchV2(
        match_id=match_id,
        competition_id="nga1",
        competition_name="Nigeria Professional League",
        country="Nigeria",
        season="2024-25",
        round=None,
        match_date=date(2025, 1, 1),
        kickoff_utc=None,
        date_precision="date",
        home_team="Home FC",
        away_team="Away FC",
        home_goals=2,
        away_goals=1,
        source=source_id,
        retrieved_at_utc=datetime(2026, 12, 15, tzinfo=timezone.utc),
        upstream_source="OpenFootball World",
        upstream_source_url="https://github.com/openfootball/world",
        upstream_licence="CC0-1.0",
    )


def test_permission_is_checked_before_adapter_is_called(tmp_path):
    called = False

    def adapter(_source):
        nonlocal called
        called = True
        return [record()]

    with pytest.raises(PermissionError, match="not approved for model training"):
        ingest_registered_source(
            source(), adapter, tmp_path / "data.csv", purpose="model_training"
        )
    assert called is False
    assert not (tmp_path / "data.csv").exists()


def test_valid_batch_publishes_snapshot_and_audit_report(tmp_path):
    output = tmp_path / "canonical.csv"
    report = ingest_registered_source(
        source(), lambda _source: [record()], output,
        ingested_at_utc=datetime(2026, 12, 15, tzinfo=timezone.utc),
    )
    assert report["row_count"] == 1
    assert output.exists()
    assert (tmp_path / "canonical.csv.report.json").exists()


def test_adapter_source_identity_mismatch_is_rejected_without_output(tmp_path):
    output = tmp_path / "canonical.csv"
    with pytest.raises(ValueError, match="source identity mismatch"):
        ingest_registered_source(source(), lambda _source: [record("other_source")], output)
    assert not output.exists()
    assert not (tmp_path / "canonical.csv.report.json").exists()


def test_empty_batch_is_rejected_without_output(tmp_path):
    output = tmp_path / "canonical.csv"
    with pytest.raises(ValueError, match="no canonical records"):
        ingest_registered_source(source(), lambda _source: [], output)
    assert not output.exists()


def test_duplicate_ids_are_rejected_without_output(tmp_path):
    output = tmp_path / "canonical.csv"
    with pytest.raises(ValueError, match="duplicate match_id"):
        ingest_registered_source(source(), lambda _source: [record(), record()], output)
    assert not output.exists()


def test_adapter_exception_leaves_no_output(tmp_path):
    output = tmp_path / "canonical.csv"

    def broken(_source):
        raise RuntimeError("provider unavailable")

    with pytest.raises(RuntimeError, match="provider unavailable"):
        ingest_registered_source(source(), broken, output)
    assert not output.exists()


def test_existing_snapshot_is_never_overwritten(tmp_path):
    output = tmp_path / "canonical.csv"
    output.write_text("keep", encoding="utf-8")
    with pytest.raises(FileExistsError, match="refusing to overwrite"):
        ingest_registered_source(source(), lambda _source: [record()], output)
    assert output.read_text(encoding="utf-8") == "keep"


def test_naive_ingestion_timestamp_is_rejected(tmp_path):
    with pytest.raises(ValueError, match="timezone-aware"):
        ingest_registered_source(
            source(), lambda _source: [record()], tmp_path / "canonical.csv",
            ingested_at_utc=datetime(2026, 12, 15),
        )
