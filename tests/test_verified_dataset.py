from datetime import date, datetime, timezone, timedelta

import pytest

from omegaplus_engine.data.schema_v2 import CanonicalMatchV2
from omegaplus_engine.data.source_reconciliation import reconcile_independent_sources
from omegaplus_engine.data.source_registry import DataSource
from omegaplus_engine.data.verified_dataset import build_verified_training_snapshot


NOW = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)


def source(name, *, enabled=True, training=True):
    return DataSource(
        source_id=name,
        provider_name=name,
        source_type="licensed_feed",
        enabled=enabled,
        training_approved=training,
    )


def record(source_id, match_id):
    return CanonicalMatchV2(
        match_id=match_id,
        competition_id="league-1",
        competition_name="League One",
        country="NG",
        season="2026",
        round=None,
        match_date=date(2026, 12, 18),
        kickoff_utc=NOW + timedelta(hours=2),
        date_precision="timestamp",
        home_team="Alpha FC",
        away_team="Beta FC",
        home_goals=2,
        away_goals=1,
        source=source_id,
        retrieved_at_utc=NOW,
        upstream_source=source_id,
        upstream_source_url=f"https://{source_id}.example/match",
        upstream_licence="approved test licence",
    )


def clean_report(rows):
    return reconcile_independent_sources(rows, reference_source="provider_a")


def test_builds_deterministic_verified_snapshot():
    rows = [record("provider_a", "a-1"), record("provider_b", "b-1")]
    report = clean_report(rows)
    registry = {name: source(name) for name in ("provider_a", "provider_b")}
    snapshot = build_verified_training_snapshot(
        rows, source_registry=registry, reconciliation=report, created_at_utc=NOW
    )
    assert snapshot.record_count == 2
    assert snapshot.source_ids == ("provider_a", "provider_b")
    assert len(snapshot.content_sha256) == 64
    again = build_verified_training_snapshot(
        rows, source_registry=registry, reconciliation=report, created_at_utc=NOW
    )
    assert snapshot.content_sha256 == again.content_sha256


def test_rejects_any_reconciliation_discrepancy():
    rows = [record("provider_a", "a-1"), record("provider_b", "b-1")]
    extra = record("provider_b", "b-2")
    report = clean_report(rows + [extra])
    with pytest.raises(ValueError, match="discrepancies"):
        build_verified_training_snapshot(
            rows + [extra],
            source_registry={name: source(name) for name in ("provider_a", "provider_b")},
            reconciliation=report,
        )


def test_rejects_source_without_training_approval():
    rows = [record("provider_a", "a-1"), record("provider_b", "b-1")]
    registry = {"provider_a": source("provider_a"), "provider_b": source("provider_b", training=False)}
    with pytest.raises(PermissionError, match="not approved for model training"):
        build_verified_training_snapshot(rows, source_registry=registry, reconciliation=clean_report(rows))


def test_rejects_disabled_source():
    rows = [record("provider_a", "a-1"), record("provider_b", "b-1")]
    registry = {"provider_a": source("provider_a"), "provider_b": source("provider_b", enabled=False)}
    with pytest.raises(PermissionError, match="disabled"):
        build_verified_training_snapshot(rows, source_registry=registry, reconciliation=clean_report(rows))


def test_rejects_unregistered_source():
    rows = [record("provider_a", "a-1"), record("provider_b", "b-1")]
    with pytest.raises(PermissionError, match="absent from approved registry"):
        build_verified_training_snapshot(
            rows,
            source_registry={"provider_a": source("provider_a")},
            reconciliation=clean_report(rows),
        )


def test_rejects_date_only_rows():
    rows = [record("provider_a", "a-1"), record("provider_b", "b-1")]
    from dataclasses import replace
    date_only = replace(rows[0], kickoff_utc=None, date_precision="date")
    rows[0] = date_only
    report = clean_report(rows)
    with pytest.raises(ValueError, match="date-only"):
        build_verified_training_snapshot(
            rows, source_registry={name: source(name) for name in ("provider_a", "provider_b")},
            reconciliation=report,
        )


def test_rejects_mismatched_reconciliation_source_set():
    rows = [record("provider_a", "a-1"), record("provider_b", "b-1")]
    report = clean_report(rows)
    with pytest.raises(ValueError, match="source set"):
        build_verified_training_snapshot(
            rows,
            source_registry={name: source(name) for name in ("provider_a", "provider_b")},
            reconciliation=replace(report, compared_sources=("provider_a",)),
        )


def test_requires_timezone_aware_manifest_timestamp():
    rows = [record("provider_a", "a-1"), record("provider_b", "b-1")]
    with pytest.raises(ValueError, match="timezone-aware"):
        build_verified_training_snapshot(
            rows, source_registry={name: source(name) for name in ("provider_a", "provider_b")},
            reconciliation=clean_report(rows), created_at_utc=datetime(2026, 12, 18),
        )
