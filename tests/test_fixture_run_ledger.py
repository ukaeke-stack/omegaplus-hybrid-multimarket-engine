from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.data.schema_v2 import CanonicalMatchV2
from omegaplus_engine.data.source_registry import DataSource
from omegaplus_engine.validation.fixture_run_ledger import FixtureRunLedger
from omegaplus_engine.validation.fixture_run_planner import plan_fixture_runs

UTC = timezone.utc
NOW = datetime(2026, 12, 18, 10, 0, tzinfo=UTC)


def make_fixture(*, kickoff=NOW + timedelta(hours=2), retrieved=NOW - timedelta(minutes=1),
                 competition="league-1", source_id="licensed-feed"):
    return CanonicalMatchV2(
        match_id="fixture-1", competition_id=competition, competition_name="League",
        country="Nigeria", season="2026", round=None, match_date=kickoff.date(),
        kickoff_utc=kickoff, date_precision="timestamp",
        home_team="Home FC", away_team="Away FC", home_goals=0, away_goals=0,
        source=source_id, retrieved_at_utc=retrieved, upstream_source="Feed",
        upstream_source_url="https://feed.example/match/1", upstream_licence="contract-1",
    )


def make_source(enabled=True):
    return DataSource(
        source_id="licensed-feed", provider_name="Licensed Feed",
        source_type="licensed_feed", enabled=enabled,
    )


def make_plan(fixture):
    return plan_fixture_runs(
        [fixture], fixture_statuses={"fixture-1": "scheduled"},
        sources={"licensed-feed": make_source()}, now_utc=NOW,
        lookahead=timedelta(days=1), max_feed_age=timedelta(hours=1),
    )


def test_plan_persistence_is_idempotent(tmp_path):
    ledger = FixtureRunLedger(tmp_path / "runs.sqlite")
    plan = make_plan(make_fixture())
    first = ledger.persist_plan(plan)
    second = ledger.persist_plan(plan)
    assert first == second
    assert ledger.counts() == {"plans": 1, "claims": 0, "events": 1}


def test_persistent_plan_survives_reopen(tmp_path):
    path = tmp_path / "runs.sqlite"
    first = FixtureRunLedger(path)
    plan_id = first.persist_plan(make_plan(make_fixture()))
    first.close()
    second = FixtureRunLedger(path)
    claim = second.claim_eligible_run(
        plan_id, make_plan(make_fixture()).decisions[0], make_fixture(),
        current_provider_status="scheduled", source=make_source(),
        now_utc=NOW, max_feed_age=timedelta(hours=1),
    )
    assert claim.startswith("claim_")
    assert second.counts() == {"plans": 1, "claims": 1, "events": 2}


def test_duplicate_claim_is_rejected_even_on_replay(tmp_path):
    ledger = FixtureRunLedger(tmp_path / "runs.sqlite")
    fixture = make_fixture()
    plan = make_plan(fixture)
    plan_id = ledger.persist_plan(plan)
    args = (plan_id, plan.decisions[0], fixture)
    kwargs = dict(current_provider_status="scheduled", source=make_source(),
                  now_utc=NOW, max_feed_age=timedelta(hours=1))
    ledger.claim_eligible_run(*args, **kwargs)
    with pytest.raises(ValueError):
        ledger.claim_eligible_run(*args, **kwargs)


@pytest.mark.parametrize("change", ["kickoff", "competition", "source", "status", "stale"])
def test_changed_or_stale_fixture_cannot_be_claimed(tmp_path, change):
    original = make_fixture()
    ledger = FixtureRunLedger(tmp_path / "runs.sqlite")
    plan = make_plan(original)
    plan_id = ledger.persist_plan(plan)
    current = original
    status = "scheduled"
    source = make_source()
    now = NOW
    if change == "kickoff":
        current = make_fixture(kickoff=NOW + timedelta(hours=3))
    elif change == "competition":
        current = make_fixture(competition="league-2")
    elif change == "source":
        current = make_fixture(source_id="other-feed")
        source = DataSource(source_id="other-feed", provider_name="Other",
                            source_type="licensed_feed", enabled=True)
    elif change == "status":
        status = "postponed"
    elif change == "stale":
        current = make_fixture(retrieved=NOW - timedelta(hours=3))
    with pytest.raises((ValueError, PermissionError)):
        ledger.claim_eligible_run(
            plan_id, plan.decisions[0], current, current_provider_status=status,
            source=source, now_utc=now, max_feed_age=timedelta(hours=1),
        )


def test_disabled_source_cannot_be_claimed(tmp_path):
    fixture = make_fixture()
    ledger = FixtureRunLedger(tmp_path / "runs.sqlite")
    plan = make_plan(fixture)
    plan_id = ledger.persist_plan(plan)
    with pytest.raises(PermissionError):
        ledger.claim_eligible_run(
            plan_id, plan.decisions[0], fixture, current_provider_status="scheduled",
            source=make_source(False), now_utc=NOW, max_feed_age=timedelta(hours=1),
        )


def test_claim_rejects_naive_now_and_unknown_plan(tmp_path):
    fixture = make_fixture()
    ledger = FixtureRunLedger(tmp_path / "runs.sqlite")
    plan = make_plan(fixture)
    with pytest.raises(KeyError):
        ledger.claim_eligible_run(
            "unknown", plan.decisions[0], fixture, current_provider_status="scheduled",
            source=make_source(), now_utc=NOW, max_feed_age=timedelta(hours=1),
        )
    plan_id = ledger.persist_plan(plan)
    with pytest.raises(ValueError, match="timezone-aware"):
        ledger.claim_eligible_run(
            plan_id, plan.decisions[0], fixture, current_provider_status="scheduled",
            source=make_source(), now_utc=datetime(2026, 12, 18, 10),
            max_feed_age=timedelta(hours=1),
        )


def test_claim_requires_matching_plan_decision(tmp_path):
    fixture = make_fixture()
    ledger = FixtureRunLedger(tmp_path / "runs.sqlite")
    plan = make_plan(fixture)
    plan_id = ledger.persist_plan(plan)
    forged = plan.decisions[0].__class__(
        fixture_id="different-fixture", competition_id="league-1",
        source_id="licensed-feed", kickoff_utc=fixture.kickoff_utc,
        status="eligible", reason="forged",
    )
    with pytest.raises(ValueError, match="identity changed"):
        ledger.claim_eligible_run(
            plan_id, forged, fixture, current_provider_status="scheduled",
            source=make_source(), now_utc=NOW, max_feed_age=timedelta(hours=1),
        )


def test_claim_tables_are_append_only(tmp_path):
    ledger = FixtureRunLedger(tmp_path / "runs.sqlite")
    plan_id = ledger.persist_plan(make_plan(make_fixture()))
    with pytest.raises(Exception):
        ledger._db.execute("UPDATE fixture_run_plans SET plan_sha256='bad'")
    assert ledger.counts()["plans"] == 1
    assert plan_id.startswith("plan_")

def test_claim_cannot_upgrade_a_skipped_persisted_decision(tmp_path):
    fixture = make_fixture()
    skipped_plan = plan_fixture_runs(
        [fixture], fixture_statuses={"fixture-1": "postponed"},
        sources={"licensed-feed": make_source()}, now_utc=NOW,
        lookahead=timedelta(days=1), max_feed_age=timedelta(hours=1),
    )
    ledger = FixtureRunLedger(tmp_path / "runs.sqlite")
    plan_id = ledger.persist_plan(skipped_plan)
    forged_eligible = skipped_plan.decisions[0].__class__(
        fixture_id="fixture-1", competition_id="league-1",
        source_id="licensed-feed", kickoff_utc=fixture.kickoff_utc,
        status="eligible", reason="passes",
    )
    with pytest.raises(ValueError, match="does not exactly match"):
        ledger.claim_eligible_run(
            plan_id, forged_eligible, fixture, current_provider_status="scheduled",
            source=make_source(), now_utc=NOW, max_feed_age=timedelta(hours=1),
        )



def test_execution_intent_is_idempotent_and_binds_one_request(tmp_path):
    ledger = FixtureRunLedger(tmp_path / "runs.sqlite")
    fixture = make_fixture()
    plan = make_plan(fixture)
    plan_id = ledger.persist_plan(plan)
    claim_id = ledger.claim_eligible_run(
        plan_id, plan.decisions[0], fixture, current_provider_status="scheduled",
        source=make_source(), now_utc=NOW, max_feed_age=timedelta(hours=1),
    )
    digest = "a" * 64
    first = ledger.record_execution_intent(claim_id, digest, NOW)
    replay = ledger.record_execution_intent(claim_id, digest, NOW + timedelta(minutes=1))
    assert replay == first
    with pytest.raises(ValueError, match="different request"):
        ledger.record_execution_intent(claim_id, "b" * 64, NOW)


def test_execution_receipt_is_append_only_and_requires_intent(tmp_path):
    ledger = FixtureRunLedger(tmp_path / "runs.sqlite")
    fixture = make_fixture()
    plan = make_plan(fixture)
    plan_id = ledger.persist_plan(plan)
    claim_id = ledger.claim_eligible_run(
        plan_id, plan.decisions[0], fixture, current_provider_status="scheduled",
        source=make_source(), now_utc=NOW, max_feed_age=timedelta(hours=1),
    )
    kwargs = dict(
        claim_id=claim_id, forecast_id="shadow-forecast-1",
        model_sha256="a" * 64, dataset_sha256="b" * 64,
        over25_probability=0.63, recorded_at_utc=NOW,
    )
    with pytest.raises(ValueError, match="intent must exist"):
        ledger.record_execution_receipt(**kwargs)
    ledger.record_execution_intent(claim_id, "c" * 64, NOW)
    first = ledger.record_execution_receipt(**kwargs)
    replay = ledger.record_execution_receipt(**{**kwargs, "recorded_at_utc": NOW + timedelta(minutes=1)})
    assert replay == first
    with pytest.raises(ValueError, match="conflicting completion receipt"):
        ledger.record_execution_receipt(**{**kwargs, "forecast_id": "shadow-forecast-2"})
    with pytest.raises(Exception):
        ledger._db.execute("UPDATE fixture_run_execution_receipts SET forecast_id='changed'")
