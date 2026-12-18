from datetime import datetime, timedelta, timezone
import hashlib
import json

import pytest

import omegaplus_engine.strategy.champion as champion_module

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.strategy.champion import AutoPromotionAuthorization, ChampionRegistry
from omegaplus_engine.strategy.market_eligibility import MarketEligibilityRegistry
from omegaplus_engine.strategy.contracts import StrategyCandidate
from omegaplus_engine.strategy.runtime import run_candidate_shadow_forecast, run_champion_shadow_forecast
from omegaplus_engine.strategy.shadow import ShadowForecastLedger

UTC = timezone.utc
BASE = datetime(2025, 1, 1, tzinfo=UTC)
NOW = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)


def candidate(half_life=90, code_version="git:runtime-test"):
    return StrategyCandidate(
        market_id="over_2_5",
        strategy_family="poisson_decay",
        parameters={"half_life_days": half_life, "prior_strength": 8},
        code_version=code_version,
        hypothesis=f"Run the strategy with half-life {half_life}.",
    )


def records():
    teams = (("A", "B"), ("B", "C"), ("C", "A"))
    scores = ((2, 1), (0, 0), (1, 2), (3, 1), (1, 1), (2, 2), (0, 1), (4, 0))
    result = []
    for day in range(1, 25):
        home, away = teams[(day - 1) % len(teams)]
        hg, ag = scores[(day - 1) % len(scores)]
        kickoff = BASE + timedelta(days=day)
        result.append(MatchRecord(
            str(day), kickoff, "League", home, away, hg, ag,
            "test-source", kickoff + timedelta(hours=2),
        ))
    return result



def approved_eligibility_registry(market_id="over_2_5", evidence_fingerprint=None):
    registry = MarketEligibilityRegistry()
    evidence = evidence_fingerprint or ("sha256:" + "f" * 64)
    registry.set_state(
        market_id, "awaiting_human_approval",
        reason="independent evidence ready for review",
        actor="research-operator", occurred_at_utc=NOW,
        evidence_fingerprint=evidence,
    )
    registry.set_state(
        market_id, "approved", reason="review completed",
        actor="named-reviewer", occurred_at_utc=NOW,
        evidence_fingerprint=evidence,
    )
    return registry

def register_champion(monkeypatch):
    registry = ChampionRegistry()
    authorization = AutoPromotionAuthorization(
        authorization_id="runtime-auth",
        actor="accountable-operator",
        policy_version="shadow-runtime-v1",
        allowed_market_ids=("over_2_5",),
        max_promotions_per_30_days=2,
        minimum_hours_between_promotions=24,
        valid_from_utc=NOW - timedelta(days=1),
        expires_at_utc=NOW + timedelta(days=90),
        enabled=True,
    )
    registry.register_authorization(authorization, registered_at_utc=NOW)
    item = candidate()
    verified = {
        "candidate_id": item.candidate_id,
        "market_id": item.market_id,
        "candidate_artifact_fingerprint": item.artifact_fingerprint,
        "eligible_for_human_promotion_review": True,
        "promotion_eligible": False,
        "deployment_authorized": False,
        "fixture_partition_verified": True,
        "fixture_partition_fingerprint": "sha256:" + "b" * 64,
        "experiment_id": "experiment_runtime_verified",
        "research_artifact_id": "evaluation_" + "c" * 24,
        "research_artifact_fingerprint": "sha256:" + "d" * 64,
        "policy_version": "shadow-runtime-v1",
        "reasons": [],
    }
    verified["assessment_fingerprint"] = "sha256:" + hashlib.sha256(
        json.dumps(verified, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    ).hexdigest()
    monkeypatch.setattr(
        champion_module,
        "assess_registered_promotion_eligibility_with_partitions",
        lambda *args: verified,
    )
    registry.promote_from_registered_evidence(
        item,
        experiment_registry=object(),
        experiment_id="experiment_runtime_verified",
        holdout=object(),
        shadow_ledger=object(),
        policy=object(),
        partitions=object(),
        eligibility_registry=approved_eligibility_registry(evidence_fingerprint=verified["assessment_fingerprint"]),
        authorization_id=authorization.authorization_id,
        occurred_at_utc=NOW,
    )
    return registry, item

def test_registered_champion_runs_as_version_checked_shadow_forecast(monkeypatch):
    registry, item = register_champion(monkeypatch)
    result = run_champion_shadow_forecast(
        registry, "over_2_5", records(),
        eligibility_registry=approved_eligibility_registry(),
        fit_cutoff_utc=NOW - timedelta(days=1),
        forecast_at_utc=NOW + timedelta(days=1),
        expected_code_version="git:runtime-test",
        home_team="A", away_team="B", competition="League",
    )
    assert result["candidate_id"] == item.candidate_id
    assert result["artifact_fingerprint"] == item.artifact_fingerprint
    assert result["forecast"]["status"] == "research_forecast_not_validated"
    assert 0 <= result["forecast"]["prediction"]["over_2_5_probability"] <= 1
    assert result["status"] == "shadow_forecast_not_production"
    assert result["production_eligible"] is False
    assert result["deployment_authorized"] is False
    registry.close()


def test_shadow_runtime_rejects_missing_champion_and_wrong_code_version(monkeypatch):
    registry = ChampionRegistry()
    with pytest.raises(LookupError, match="no registered champion"):
        run_champion_shadow_forecast(
            registry, "over_2_5", records(),
            eligibility_registry=approved_eligibility_registry(),
            fit_cutoff_utc=NOW - timedelta(days=1),
            forecast_at_utc=NOW + timedelta(days=1),
            expected_code_version="git:runtime-test",
            home_team="A", away_team="B", competition="League",
        )
    registry.close()

    registry, _ = register_champion(monkeypatch)
    with pytest.raises(RuntimeError, match="code version"):
        run_champion_shadow_forecast(
            registry, "over_2_5", records(),
            eligibility_registry=approved_eligibility_registry(),
            fit_cutoff_utc=NOW - timedelta(days=1),
            forecast_at_utc=NOW + timedelta(days=1),
            expected_code_version="git:wrong-version",
            home_team="A", away_team="B", competition="League",
        )
    registry.close()


def test_shadow_runtime_rejects_cutoff_at_or_after_forecast_time(monkeypatch):
    registry, _ = register_champion(monkeypatch)
    with pytest.raises(ValueError, match="earlier than forecast_at_utc"):
        run_champion_shadow_forecast(
            registry, "over_2_5", records(),
            eligibility_registry=approved_eligibility_registry(),
            fit_cutoff_utc=NOW + timedelta(days=1),
            forecast_at_utc=NOW + timedelta(days=1),
            expected_code_version="git:runtime-test",
            home_team="A", away_team="B", competition="League",
        )
    registry.close()


def test_shadow_runtime_rejects_market_mismatch(monkeypatch):
    registry, _ = register_champion(monkeypatch)
    with pytest.raises(PermissionError, match="market is not approved"):
        run_champion_shadow_forecast(
            registry, "btts", records(),
            eligibility_registry=approved_eligibility_registry(),
            fit_cutoff_utc=NOW - timedelta(days=1),
            forecast_at_utc=NOW + timedelta(days=1),
            expected_code_version="git:runtime-test",
            home_team="A", away_team="B", competition="League",
        )
    registry.close()



def test_shadow_runtime_rejects_forecasts_before_champion_activation(monkeypatch):
    registry, _ = register_champion(monkeypatch)
    with pytest.raises(ValueError, match="cannot precede champion activation"):
        run_champion_shadow_forecast(
            registry, "over_2_5", records(),
            eligibility_registry=approved_eligibility_registry(),
            fit_cutoff_utc=NOW - timedelta(days=2),
            forecast_at_utc=NOW - timedelta(hours=1),
            expected_code_version="git:runtime-test",
            home_team="A", away_team="B", competition="League",
        )
    registry.close()



def test_research_candidate_is_shadowed_against_active_champion_and_persisted(monkeypatch):
    registry, active_champion = register_champion(monkeypatch)
    research_candidate = candidate(180)
    ledger = ShadowForecastLedger()
    result = run_candidate_shadow_forecast(
        registry, research_candidate, active_champion, records(),
        eligibility_registry=approved_eligibility_registry(),
        ledger=ledger,
        match_id="prospective-fixture-001",
        competition="League",
        kickoff_utc=NOW + timedelta(days=2),
        fit_cutoff_utc=NOW - timedelta(days=1),
        forecast_at_utc=NOW + timedelta(days=1),
        candidate_frozen_at_utc=NOW,
        research_dataset_fingerprint="sha256:" + "a" * 64,
        expected_candidate_code_version="git:runtime-test",
        expected_benchmark_code_version="git:runtime-test",
        home_team="A", away_team="B",
    )
    assert result["status"] == "paired_shadow_forecast_not_production"
    assert result["promotion_eligible"] is False
    assert result["deployment_authorized"] is False
    rows = ledger.list_forecasts("over_2_5", research_candidate.candidate_id)
    assert len(rows) == 1
    assert rows[0]["benchmark_id"] == active_champion.candidate_id
    assert rows[0]["home_team"] == "A" and rows[0]["away_team"] == "B"
    ledger.settle_fixture(
        "over_2_5", research_candidate.candidate_id, "prospective-fixture-001",
        outcome=True, source_provenance="official-results:test", settled_at_utc=NOW + timedelta(days=2, hours=3), retrieved_at_utc=NOW + timedelta(days=2, hours=4),
    )
    summary = ledger.build_evidence("over_2_5", research_candidate.candidate_id)
    assert summary["evidence"].settled_count == 1
    assert summary["evidence"].candidate_artifact_fingerprint == research_candidate.artifact_fingerprint
    ledger.close()
    registry.close()


def test_research_candidate_shadow_rejects_non_active_benchmark(monkeypatch):
    registry, active_champion = register_champion(monkeypatch)
    research_candidate = candidate(180)
    wrong_benchmark = candidate(240)
    with pytest.raises(ValueError, match="does not match the active market champion"):
        run_candidate_shadow_forecast(
            registry, research_candidate, wrong_benchmark, records(),
            eligibility_registry=approved_eligibility_registry(),
            ledger=ShadowForecastLedger(),
            match_id="wrong-benchmark-fixture",
            competition="League",
            kickoff_utc=NOW + timedelta(days=2),
            fit_cutoff_utc=NOW - timedelta(days=1),
            forecast_at_utc=NOW + timedelta(days=1),
            candidate_frozen_at_utc=NOW,
            research_dataset_fingerprint="sha256:" + "a" * 64,
            expected_candidate_code_version="git:runtime-test",
            expected_benchmark_code_version="git:runtime-test",
            home_team="A", away_team="B",
        )
    registry.close()


def _verified_assessment_for(item, policy_version="shadow-runtime-v1"):
    verified = {
        "candidate_id": item.candidate_id,
        "market_id": item.market_id,
        "candidate_artifact_fingerprint": item.artifact_fingerprint,
        "eligible_for_human_promotion_review": True,
        "promotion_eligible": False,
        "deployment_authorized": False,
        "fixture_partition_verified": True,
        "fixture_partition_fingerprint": "sha256:" + "b" * 64,
        "experiment_id": "experiment_" + item.candidate_id[:12],
        "research_artifact_id": "evaluation_" + "c" * 24,
        "research_artifact_fingerprint": "sha256:" + "d" * 64,
        "policy_version": policy_version,
        "reasons": [],
    }
    verified["assessment_fingerprint"] = "sha256:" + hashlib.sha256(
        json.dumps(verified, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    ).hexdigest()
    return verified


def test_previous_champion_snapshot_returns_full_manifest_after_promotion(monkeypatch):
    registry, first = register_champion(monkeypatch)
    second = candidate(180)
    verified = _verified_assessment_for(second)
    monkeypatch.setattr(
        champion_module, "assess_registered_promotion_eligibility_with_partitions",
        lambda *args: verified,
    )
    registry.promote_from_registered_evidence(
        second, experiment_registry=object(), experiment_id="experiment_" + second.candidate_id[:12],
        holdout=object(), shadow_ledger=object(), policy=object(), partitions=object(),
        eligibility_registry=approved_eligibility_registry(evidence_fingerprint=verified["assessment_fingerprint"]),
        authorization_id="runtime-auth", occurred_at_utc=NOW + timedelta(days=2),
    )
    previous = registry.get_previous_champion("over_2_5")
    assert previous["candidate_id"] == first.candidate_id
    assert previous["candidate"]["candidate_id"] == first.candidate_id
    assert previous["artifact_fingerprint"] == first.artifact_fingerprint
    assert registry.get_previous_champion_candidate("over_2_5") == first.candidate_id
    registry.close()


def test_active_champion_health_shadow_runs_against_previous_champion(monkeypatch):
    from omegaplus_engine.strategy.runtime import run_active_champion_health_shadow_forecast

    registry, first = register_champion(monkeypatch)
    second = candidate(180)
    verified = _verified_assessment_for(second)
    monkeypatch.setattr(
        champion_module, "assess_registered_promotion_eligibility_with_partitions",
        lambda *args: verified,
    )
    registry.promote_from_registered_evidence(
        second, experiment_registry=object(), experiment_id="experiment_" + second.candidate_id[:12],
        holdout=object(), shadow_ledger=object(), policy=object(), partitions=object(),
        eligibility_registry=approved_eligibility_registry(evidence_fingerprint=verified["assessment_fingerprint"]),
        authorization_id="runtime-auth", occurred_at_utc=NOW + timedelta(days=2),
    )
    ledger = ShadowForecastLedger()
    forecast = run_active_champion_health_shadow_forecast(
        registry, "over_2_5", records(),
        eligibility_registry=approved_eligibility_registry(),
        ledger=ledger, match_id="post-promotion-fixture",
        competition="League", kickoff_utc=NOW + timedelta(days=4),
        fit_cutoff_utc=NOW + timedelta(days=1),
        forecast_at_utc=NOW + timedelta(days=3),
        research_dataset_fingerprint="sha256:" + "e" * 64,
        expected_current_code_version="git:runtime-test",
        expected_previous_code_version="git:runtime-test",
        home_team="A", away_team="B",
    )
    assert forecast["candidate_id"] == second.candidate_id
    assert forecast["benchmark_id"] == first.candidate_id
    assert forecast["ledger_record"]["status"] == "forecast_recorded"
    assert forecast["production_eligible"] is False
    assert forecast["deployment_authorized"] is False
    rows = ledger.list_forecasts("over_2_5", second.candidate_id)
    assert len(rows) == 1
    assert rows[0]["benchmark_id"] == first.candidate_id
    ledger.close()
    registry.close()


def test_previous_champion_lookup_uses_latest_transition_after_rollback(monkeypatch):
    registry, first = register_champion(monkeypatch)
    second = candidate(180)
    verified = _verified_assessment_for(second)
    monkeypatch.setattr(
        champion_module, "assess_registered_promotion_eligibility_with_partitions",
        lambda *args: verified,
    )
    registry.promote_from_registered_evidence(
        second, experiment_registry=object(), experiment_id="experiment_" + second.candidate_id[:12],
        holdout=object(), shadow_ledger=object(), policy=object(), partitions=object(),
        eligibility_registry=approved_eligibility_registry(evidence_fingerprint=verified["assessment_fingerprint"]),
        authorization_id="runtime-auth", occurred_at_utc=NOW + timedelta(days=2),
    )
    rollback = registry.rollback(
        "over_2_5", authorization_id="runtime-auth",
        occurred_at_utc=NOW + timedelta(days=3),
        reason="test rollback", expected_current_candidate_id=second.candidate_id,
    )
    assert registry.get_champion("over_2_5")["candidate_id"] == first.candidate_id
    previous = registry.get_previous_champion("over_2_5")
    assert previous["candidate_id"] == second.candidate_id
    registry.close()


def test_shadow_runtime_fails_closed_when_market_is_not_approved(monkeypatch):
    registry, _ = register_champion(monkeypatch)
    blocked = MarketEligibilityRegistry()
    with pytest.raises(PermissionError, match="market is not approved"):
        run_champion_shadow_forecast(
            registry, "over_2_5", records(),
            eligibility_registry=blocked,
            fit_cutoff_utc=NOW - timedelta(days=1),
            forecast_at_utc=NOW + timedelta(days=1),
            expected_code_version="git:runtime-test",
            home_team="A", away_team="B", competition="League",
        )
    blocked.close()
    registry.close()



def test_suspension_remains_responsive_and_blocks_midflight_forecast_result(monkeypatch, tmp_path):
    import threading
    import omegaplus_engine.strategy.runtime as runtime_module

    champion_registry, _ = register_champion(monkeypatch)
    database = str(tmp_path / "runtime-forecast-eligibility.sqlite")
    forecasting = MarketEligibilityRegistry(database)
    suspending = MarketEligibilityRegistry(database)
    evidence = "sha256:" + "f" * 64
    forecasting.set_state(
        "over_2_5", "awaiting_human_approval",
        reason="runtime evidence ready", actor="research-operator",
        occurred_at_utc=NOW, evidence_fingerprint=evidence,
    )
    forecasting.set_state(
        "over_2_5", "approved", reason="runtime evidence reviewed",
        actor="named-reviewer", occurred_at_utc=NOW,
        evidence_fingerprint=evidence,
    )

    forecast_started = threading.Event()
    allow_forecast_to_finish = threading.Event()
    suspension_finished = threading.Event()
    errors = []
    results = []
    original_runner = runtime_module.run_strategy_candidate

    def paused_runner(*args, **kwargs):
        forecast_started.set()
        if not allow_forecast_to_finish.wait(timeout=3):
            raise TimeoutError("test did not release the forecast runner")
        return original_runner(*args, **kwargs)

    monkeypatch.setattr(runtime_module, "run_strategy_candidate", paused_runner)

    def run_forecast():
        try:
            results.append(runtime_module.run_champion_shadow_forecast(
                champion_registry, "over_2_5", records(),
                eligibility_registry=forecasting,
                fit_cutoff_utc=NOW - timedelta(days=1),
                forecast_at_utc=NOW + timedelta(days=1),
                expected_code_version="git:runtime-test",
                home_team="A", away_team="B", competition="League",
            ))
        except Exception as exc:
            errors.append(exc)

    def suspend_market():
        try:
            suspending.set_state(
                "over_2_5", "suspended", reason="concurrent safety alert",
                actor="safety-operator", occurred_at_utc=NOW + timedelta(minutes=1),
            )
        except Exception as exc:
            errors.append(exc)
        finally:
            suspension_finished.set()

    forecast_thread = threading.Thread(target=run_forecast)
    suspension_thread = threading.Thread(target=suspend_market)
    forecast_thread.start()
    assert forecast_started.wait(timeout=2)
    suspension_thread.start()

    # Safety suspension must not wait for the model-fitting operation.
    assert suspension_finished.wait(timeout=1)
    allow_forecast_to_finish.set()
    forecast_thread.join(timeout=3)
    suspension_thread.join(timeout=3)

    assert not forecast_thread.is_alive()
    assert not suspension_thread.is_alive()
    assert len(errors) == 1
    assert isinstance(errors[0], PermissionError)
    assert "suspended" in str(errors[0])
    assert results == []
    assert forecasting.get_state("over_2_5")["state"] == "suspended"

    forecasting.close()
    suspending.close()
    champion_registry.close()



def test_candidate_pair_suspension_during_fit_prevents_shadow_ledger_append(monkeypatch, tmp_path):
    import threading
    import omegaplus_engine.strategy.runtime as runtime_module

    champion_registry, active_champion = register_champion(monkeypatch)
    research_candidate = candidate(180)
    database = str(tmp_path / "candidate-suspension.sqlite")
    forecasting = MarketEligibilityRegistry(database)
    suspending = MarketEligibilityRegistry(database)
    evidence = "sha256:" + "f" * 64
    forecasting.set_state(
        "over_2_5", "awaiting_human_approval",
        reason="candidate runtime evidence ready", actor="research-operator",
        occurred_at_utc=NOW, evidence_fingerprint=evidence,
    )
    forecasting.set_state(
        "over_2_5", "approved", reason="candidate runtime evidence reviewed",
        actor="named-reviewer", occurred_at_utc=NOW,
        evidence_fingerprint=evidence,
    )

    ledger = ShadowForecastLedger()
    fit_started = threading.Event()
    release_fit = threading.Event()
    suspension_finished = threading.Event()
    errors = []
    results = []
    original_runner = runtime_module.run_strategy_candidate

    def paused_runner(*args, **kwargs):
        fit_started.set()
        if not release_fit.wait(timeout=3):
            raise TimeoutError("test did not release candidate fitting")
        return original_runner(*args, **kwargs)

    monkeypatch.setattr(runtime_module, "run_strategy_candidate", paused_runner)

    def run_candidate():
        try:
            results.append(run_candidate_shadow_forecast(
                champion_registry, research_candidate, active_champion, records(),
                eligibility_registry=forecasting, ledger=ledger,
                match_id="candidate-suspension-fixture",
                competition="League",
                kickoff_utc=NOW + timedelta(days=2),
                fit_cutoff_utc=NOW - timedelta(days=1),
                forecast_at_utc=NOW + timedelta(days=1),
                candidate_frozen_at_utc=NOW,
                research_dataset_fingerprint="sha256:" + "a" * 64,
                expected_candidate_code_version="git:runtime-test",
                expected_benchmark_code_version="git:runtime-test",
                home_team="A", away_team="B",
            ))
        except Exception as exc:
            errors.append(exc)

    def suspend():
        try:
            suspending.set_state(
                "over_2_5", "suspended", reason="candidate safety alert",
                actor="safety-operator", occurred_at_utc=NOW + timedelta(minutes=1),
            )
        except Exception as exc:
            errors.append(exc)
        finally:
            suspension_finished.set()

    forecast_thread = threading.Thread(target=run_candidate)
    suspension_thread = threading.Thread(target=suspend)
    forecast_thread.start()
    assert fit_started.wait(timeout=2)
    suspension_thread.start()
    assert suspension_finished.wait(timeout=1), "suspension must not wait for candidate fitting"
    release_fit.set()
    forecast_thread.join(timeout=3)
    suspension_thread.join(timeout=3)

    assert not forecast_thread.is_alive()
    assert not suspension_thread.is_alive()
    assert len(errors) == 1
    assert isinstance(errors[0], PermissionError)
    assert "suspended" in str(errors[0])
    assert results == []
    assert ledger.list_forecasts("over_2_5", research_candidate.candidate_id) == []
    assert forecasting.get_state("over_2_5")["state"] == "suspended"

    ledger.close()
    forecasting.close()
    suspending.close()
    champion_registry.close()



def test_health_shadow_suspension_during_fit_prevents_ledger_append(monkeypatch, tmp_path):
    import threading
    import omegaplus_engine.strategy.runtime as runtime_module
    from omegaplus_engine.strategy.runtime import run_active_champion_health_shadow_forecast

    registry, first = register_champion(monkeypatch)
    second = candidate(180)
    assessment = _verified_assessment_for(second)
    monkeypatch.setattr(
        champion_module, "assess_registered_promotion_eligibility_with_partitions",
        lambda *args: assessment,
    )
    registry.promote_from_registered_evidence(
        second, experiment_registry=object(),
        experiment_id=assessment["experiment_id"], holdout=object(),
        shadow_ledger=object(), policy=object(), partitions=object(),
        eligibility_registry=approved_eligibility_registry(
            evidence_fingerprint=assessment["assessment_fingerprint"]
        ),
        authorization_id="runtime-auth", occurred_at_utc=NOW + timedelta(days=2),
    )

    database = str(tmp_path / "health-suspension.sqlite")
    forecasting = MarketEligibilityRegistry(database)
    suspending = MarketEligibilityRegistry(database)
    evidence = "sha256:" + "f" * 64
    forecasting.set_state(
        "over_2_5", "awaiting_human_approval",
        reason="health runtime evidence ready", actor="research-operator",
        occurred_at_utc=NOW, evidence_fingerprint=evidence,
    )
    forecasting.set_state(
        "over_2_5", "approved", reason="health runtime evidence reviewed",
        actor="named-reviewer", occurred_at_utc=NOW,
        evidence_fingerprint=evidence,
    )

    ledger = ShadowForecastLedger()
    fit_started = threading.Event()
    release_fit = threading.Event()
    suspension_finished = threading.Event()
    errors = []
    results = []
    original_runner = runtime_module.run_strategy_candidate

    def paused_runner(*args, **kwargs):
        fit_started.set()
        if not release_fit.wait(timeout=3):
            raise TimeoutError("test did not release health model fitting")
        return original_runner(*args, **kwargs)

    monkeypatch.setattr(runtime_module, "run_strategy_candidate", paused_runner)

    def run_health_forecast():
        try:
            results.append(run_active_champion_health_shadow_forecast(
                registry, "over_2_5", records(),
                eligibility_registry=forecasting, ledger=ledger,
                match_id="health-suspension-fixture", competition="League",
                kickoff_utc=NOW + timedelta(days=4),
                fit_cutoff_utc=NOW + timedelta(days=1),
                forecast_at_utc=NOW + timedelta(days=3),
                research_dataset_fingerprint="sha256:" + "e" * 64,
                expected_current_code_version="git:runtime-test",
                expected_previous_code_version="git:runtime-test",
                home_team="A", away_team="B",
            ))
        except Exception as exc:
            errors.append(exc)

    def suspend():
        try:
            suspending.set_state(
                "over_2_5", "suspended", reason="health safety alert",
                actor="safety-operator", occurred_at_utc=NOW + timedelta(minutes=1),
            )
        except Exception as exc:
            errors.append(exc)
        finally:
            suspension_finished.set()

    forecast_thread = threading.Thread(target=run_health_forecast)
    suspension_thread = threading.Thread(target=suspend)
    forecast_thread.start()
    assert fit_started.wait(timeout=2)
    suspension_thread.start()
    assert suspension_finished.wait(timeout=1), "suspension must not wait for health model fitting"
    release_fit.set()
    forecast_thread.join(timeout=3)
    suspension_thread.join(timeout=3)

    assert not forecast_thread.is_alive()
    assert not suspension_thread.is_alive()
    assert len(errors) == 1
    assert isinstance(errors[0], PermissionError)
    assert "suspended" in str(errors[0])
    assert results == []
    assert ledger.list_forecasts("over_2_5", second.candidate_id) == []
    assert forecasting.get_state("over_2_5")["state"] == "suspended"

    ledger.close()
    forecasting.close()
    suspending.close()
    registry.close()
