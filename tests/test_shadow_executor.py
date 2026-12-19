from datetime import datetime, timedelta, timezone
import json

import pytest

from omegaplus_engine.data.schema_v2 import CanonicalMatchV2, canonical_v2_sha256
from omegaplus_engine.data.source_registry import DataSource
from omegaplus_engine.data.verified_dataset import VerifiedDatasetSnapshot
from omegaplus_engine.data.persistent_snapshot import persist_verified_snapshot
from omegaplus_engine.models.artifacts import create_research_model_artifact
from omegaplus_engine.models.verified_training import train_decayed_poisson_or_dixon_coles_from_verified_artifact
from omegaplus_engine.validation.fixture_run_ledger import FixtureRunLedger
from omegaplus_engine.validation.fixture_run_planner import plan_fixture_runs
from omegaplus_engine.validation.shadow_executor import execute_claimed_shadow_run
from omegaplus_engine.validation.shadow_ledger import Over25ShadowLedger
from omegaplus_engine.validation.shadow_operations import ShadowOperationsJournal

UTC = timezone.utc
NOW = datetime(2025, 3, 2, 10, 0, tzinfo=UTC)


def source():
    return DataSource(
        source_id="licensed-feed", provider_name="Licensed Feed",
        source_type="licensed_feed", enabled=True, training_approved=True,
    )


def history_rows():
    scores = ((2, 1), (1, 0), (0, 2), (3, 1), (1, 2), (2, 2), (2, 0), (0, 1))
    rows = []
    for i, (hg, ag) in enumerate(scores, 1):
        kickoff = datetime(2025, 1, i, 15, tzinfo=UTC)
        rows.append(CanonicalMatchV2(
            match_id=f"history-{i}", competition_id="league-1",
            competition_name="League One", country="Test", season="2025",
            round=None, match_date=kickoff.date(), kickoff_utc=kickoff,
            date_precision="timestamp", home_team=f"Home {i % 3}",
            away_team=f"Away {i % 3}", home_goals=hg, away_goals=ag,
            source="licensed-feed",
            retrieved_at_utc=datetime(2025, 2, 1, tzinfo=UTC),
            upstream_source="Licensed Feed",
            upstream_source_url=f"https://feed.example/history/{i}",
            upstream_licence="contract-v1",
        ))
    return rows


def future_fixture():
    kickoff = NOW + timedelta(hours=2)
    return CanonicalMatchV2(
        match_id="future-1", competition_id="league-1",
        competition_name="League One", country="Test", season="2025",
        round=None, match_date=kickoff.date(), kickoff_utc=kickoff,
        date_precision="timestamp", home_team="Home 1", away_team="Away 2",
        home_goals=0, away_goals=0, source="licensed-feed",
        retrieved_at_utc=NOW - timedelta(minutes=1),
        upstream_source="Licensed Feed", upstream_source_url="https://feed.example/future/1",
        upstream_licence="contract-v1",
    )


def prepare(tmp_path):
    rows = history_rows()
    snapshot = VerifiedDatasetSnapshot(
        schema_version="verified-training-snapshot-v1",
        created_at_utc="2025-02-01T00:00:00Z", records=tuple(rows),
        record_count=len(rows), source_ids=("licensed-feed",),
        content_sha256=canonical_v2_sha256(rows),
        reconciliation_reference_source="official",
        reconciliation_sources=("licensed-feed", "official"),
    )
    snapshot_path = tmp_path / "snapshot.json"
    persist_verified_snapshot(snapshot, snapshot_path,
                              approval_references={"licensed-feed": "approval-v1"})
    run = train_decayed_poisson_or_dixon_coles_from_verified_artifact(
        snapshot_path, fit_cutoff_utc=datetime(2025, 3, 1, tzinfo=UTC),
        half_life_days=60, rho=-0.05, code_version="git:test-version",
    )
    model_path = tmp_path / "model.json"
    create_research_model_artifact(run, model_path)

    fixture = future_fixture()
    source_map = {"licensed-feed": source()}
    plan = plan_fixture_runs(
        [fixture], fixture_statuses={fixture.match_id: "scheduled"},
        sources=source_map, now_utc=NOW, lookahead=timedelta(days=1),
        max_feed_age=timedelta(hours=1),
    )
    runs = FixtureRunLedger(tmp_path / "runs.sqlite")
    plan_id = runs.persist_plan(plan)
    claim_id = runs.claim_eligible_run(
        plan_id, plan.decisions[0], fixture,
        current_provider_status="scheduled", source=source(),
        now_utc=NOW, max_feed_age=timedelta(hours=1),
    )
    return fixture, source_map, model_path, snapshot_path, runs, claim_id


def execute(tmp_path, prepared):
    fixture, sources, model_path, snapshot_path, runs, claim_id = prepared
    ledger = Over25ShadowLedger(tmp_path / "shadow.sqlite")
    journal = ShadowOperationsJournal(tmp_path / "ops.sqlite")
    result = execute_claimed_shadow_run(
        claim_id=claim_id, fixture=fixture, current_provider_status="scheduled",
        source_registry=sources, model_artifact_path=model_path,
        dataset_snapshot_path=snapshot_path, fixture_run_ledger=runs,
        shadow_ledger=ledger, operations_journal=journal, run_id="test-run",
        now_utc=NOW, maximum_feed_age=timedelta(hours=1),
        maximum_model_age=timedelta(days=5),
    )
    return result, ledger, journal


def test_lease_guard_is_checked_before_forecast_side_effects(tmp_path):
    prepared = prepare(tmp_path)
    fixture, sources, model_path, snapshot_path, runs, claim_id = prepared
    ledger = Over25ShadowLedger(tmp_path / "guarded-shadow.sqlite")
    journal = ShadowOperationsJournal(tmp_path / "guarded-ops.sqlite")
    calls = []

    def guard():
        calls.append("checked")

    result = execute_claimed_shadow_run(
        claim_id=claim_id, fixture=fixture, current_provider_status="scheduled",
        source_registry=sources, model_artifact_path=model_path,
        dataset_snapshot_path=snapshot_path, fixture_run_ledger=runs,
        shadow_ledger=ledger, operations_journal=journal, run_id="guarded-run",
        now_utc=NOW, maximum_feed_age=timedelta(hours=1),
        maximum_model_age=timedelta(days=5), lease_guard=guard,
    )
    assert result["status"] == "shadow_forecast_recorded"
    assert len(calls) >= 3
    assert ledger.summary()["pending_fixtures"] == 1

def test_lease_guard_failure_blocks_forecast_side_effects(tmp_path):
    prepared = prepare(tmp_path)
    fixture, sources, model_path, snapshot_path, runs, claim_id = prepared
    ledger = Over25ShadowLedger(tmp_path / "blocked-shadow.sqlite")
    journal = ShadowOperationsJournal(tmp_path / "blocked-ops.sqlite")

    def lost_lease():
        raise PermissionError("lease lost")

    with pytest.raises(PermissionError, match="lease lost"):
        execute_claimed_shadow_run(
            claim_id=claim_id, fixture=fixture, current_provider_status="scheduled",
            source_registry=sources, model_artifact_path=model_path,
            dataset_snapshot_path=snapshot_path, fixture_run_ledger=runs,
            shadow_ledger=ledger, operations_journal=journal, run_id="blocked-run",
            now_utc=NOW, maximum_feed_age=timedelta(hours=1),
            maximum_model_age=timedelta(days=5), lease_guard=lost_lease,
        )
    assert ledger.summary()["pending_fixtures"] == 0
    assert journal.counts()["events"] == 0


def test_verified_claim_executes_one_over25_shadow_forecast(tmp_path):
    prepared = prepare(tmp_path)
    result, ledger, _ = execute(tmp_path, prepared)
    assert result["status"] == "shadow_forecast_recorded"
    assert result["market"] == "over_2_5_goals"
    assert 0 <= result["probability"] <= 1
    assert ledger.summary()["pending_fixtures"] == 1


def test_tampered_model_artifact_is_rejected_before_forecast(tmp_path):
    prepared = prepare(tmp_path)
    model_path = prepared[2]
    envelope = json.loads(model_path.read_text(encoding="utf-8"))
    envelope["payload"]["lifecycle_status"] = "production"
    model_path.write_text(json.dumps(envelope), encoding="utf-8")
    fixture, sources, _, snapshot_path, runs, claim_id = prepared
    ledger = Over25ShadowLedger(tmp_path / "shadow.sqlite")
    journal = ShadowOperationsJournal(tmp_path / "ops.sqlite")
    with pytest.raises(ValueError, match="integrity"):
        execute_claimed_shadow_run(
            claim_id=claim_id, fixture=fixture, current_provider_status="scheduled",
            source_registry=sources, model_artifact_path=model_path,
            dataset_snapshot_path=snapshot_path, fixture_run_ledger=runs,
            shadow_ledger=ledger, operations_journal=journal, run_id="tamper-test",
            now_utc=NOW, maximum_feed_age=timedelta(hours=1),
            maximum_model_age=timedelta(days=5),
        )
    assert ledger.summary()["pending_fixtures"] == 0


def test_mismatched_training_dataset_is_rejected(tmp_path):
    prepared = prepare(tmp_path)
    fixture, sources, model_path, snapshot_path, runs, claim_id = prepared
    payload = json.loads(snapshot_path.read_text(encoding="utf-8"))
    payload["manifest"]["source_approval_references"]["licensed-feed"] = "different-approval"
    # Keep snapshot content integrity valid; the model still references the old approval.
    snapshot_path.write_text(json.dumps(payload), encoding="utf-8")
    ledger = Over25ShadowLedger(tmp_path / "shadow.sqlite")
    journal = ShadowOperationsJournal(tmp_path / "ops.sqlite")
    with pytest.raises(ValueError, match="approval references"):
        execute_claimed_shadow_run(
            claim_id=claim_id, fixture=fixture, current_provider_status="scheduled",
            source_registry=sources, model_artifact_path=model_path,
            dataset_snapshot_path=snapshot_path, fixture_run_ledger=runs,
            shadow_ledger=ledger, operations_journal=journal, run_id="approval-mismatch",
            now_utc=NOW, maximum_feed_age=timedelta(hours=1),
            maximum_model_age=timedelta(days=5),
        )
    assert ledger.summary()["pending_fixtures"] == 0

def test_forecast_receipt_survives_journal_crash_and_recovers_once(tmp_path, monkeypatch):
    prepared = prepare(tmp_path)
    fixture, sources, model_path, snapshot_path, runs, claim_id = prepared
    ledger = Over25ShadowLedger(tmp_path / "shadow.sqlite")
    journal = ShadowOperationsJournal(tmp_path / "ops.sqlite")
    original = journal.record_once

    def interrupted(**kwargs):
        raise OSError("simulated process interruption before journal write")

    monkeypatch.setattr(journal, "record_once", interrupted)
    with pytest.raises(OSError, match="simulated process interruption"):
        execute_claimed_shadow_run(
            claim_id=claim_id, fixture=fixture, current_provider_status="scheduled",
            source_registry=sources, model_artifact_path=model_path,
            dataset_snapshot_path=snapshot_path, fixture_run_ledger=runs,
            shadow_ledger=ledger, operations_journal=journal, run_id="recovery-run",
            now_utc=NOW, maximum_feed_age=timedelta(hours=1),
            maximum_model_age=timedelta(days=5),
        )

    assert ledger.summary()["pending_fixtures"] == 1
    receipt = ledger.get_execution_receipt(claim_id)
    monkeypatch.setattr(journal, "record_once", original)
    recovered = execute_claimed_shadow_run(
        claim_id=claim_id, fixture=fixture, current_provider_status="scheduled",
        source_registry=sources, model_artifact_path=model_path,
        dataset_snapshot_path=snapshot_path, fixture_run_ledger=runs,
        shadow_ledger=ledger, operations_journal=journal, run_id="different-retry-run",
        now_utc=NOW + timedelta(minutes=1), maximum_feed_age=timedelta(hours=1),
        maximum_model_age=timedelta(days=5),
    )
    assert recovered["forecast_id"] == receipt["forecast_id"]
    assert recovered["recovered"] is True
    assert ledger.summary()["pending_fixtures"] == 1
    assert journal.counts()["events"] == 1


def test_replaying_completed_claim_does_not_duplicate_forecast_or_journal(tmp_path):
    prepared = prepare(tmp_path)
    first, ledger, journal = execute(tmp_path, prepared)
    fixture, sources, model_path, snapshot_path, runs, claim_id = prepared
    second = execute_claimed_shadow_run(
        claim_id=claim_id, fixture=fixture, current_provider_status="scheduled",
        source_registry=sources, model_artifact_path=model_path,
        dataset_snapshot_path=snapshot_path, fixture_run_ledger=runs,
        shadow_ledger=ledger, operations_journal=journal, run_id="retry-run",
        now_utc=NOW + timedelta(minutes=1), maximum_feed_age=timedelta(hours=1),
        maximum_model_age=timedelta(days=5),
    )
    assert second["forecast_id"] == first["forecast_id"]
    assert second["recovered"] is True
    assert ledger.summary()["pending_fixtures"] == 1
    assert journal.counts()["events"] == 1




def test_lease_loss_after_atomic_receipt_recovers_journal_on_retry(tmp_path):
    prepared = prepare(tmp_path)
    fixture, sources, model_path, snapshot_path, runs, claim_id = prepared
    ledger = Over25ShadowLedger(tmp_path / "lease-recovery-shadow.sqlite")
    journal = ShadowOperationsJournal(tmp_path / "lease-recovery-ops.sqlite")
    calls = {"count": 0}

    def lose_after_receipt():
        calls["count"] += 1
        if calls["count"] == 3:
            raise PermissionError("lease lost after receipt commit")

    args = dict(
        claim_id=claim_id, fixture=fixture, current_provider_status="scheduled",
        source_registry=sources, model_artifact_path=model_path,
        dataset_snapshot_path=snapshot_path, fixture_run_ledger=runs,
        shadow_ledger=ledger, operations_journal=journal, run_id="lease-recovery-run",
        now_utc=NOW, maximum_feed_age=timedelta(hours=1),
        maximum_model_age=timedelta(days=5),
    )
    with pytest.raises(PermissionError, match="lease lost"):
        execute_claimed_shadow_run(**args, lease_guard=lose_after_receipt)

    receipt = ledger.get_execution_receipt(claim_id)
    assert receipt["forecast_id"]
    assert journal.counts()["events"] == 0
    recovered = execute_claimed_shadow_run(**args, lease_guard=lambda: None)
    assert recovered["forecast_id"] == receipt["forecast_id"]
    assert recovered["recovered"] is True
    assert journal.counts()["events"] == 1
