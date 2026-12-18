from datetime import datetime, timezone

import pytest

from omegaplus_engine.data.observation_ledger import ObservationLedger
from omegaplus_engine.markets.production_service import (
    StartupRecoveryError,
    run_production_service,
)
from omegaplus_engine.markets.polling import ProviderPollingRegistry
from omegaplus_engine.markets.registry import MarketDiscoveryRegistry
from omegaplus_engine.markets.training_handoff import SQLiteTrainingInbox
from omegaplus_engine.markets.provider_candidate_registry import ProviderCandidateRegistry
from omegaplus_engine.markets.production_runtime import ProductionProviderDiscoveryRuntime
from omegaplus_engine.markets.discovery import DiscoveryPolicy


NOW = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)


class StopImmediately:
    def is_set(self):
        return True

    def wait(self, timeout=None):
        return True


def stores(tmp_path):
    return (
        ObservationLedger(tmp_path / "observations.sqlite"),
        MarketDiscoveryRegistry(tmp_path / "markets.sqlite"),
        SQLiteTrainingInbox(tmp_path / "inbox.sqlite"),
    )


def runtime(tmp_path):
    return ProductionProviderDiscoveryRuntime(
        candidate_registry=ProviderCandidateRegistry(tmp_path / "candidates.sqlite"),
        market_registry=MarketDiscoveryRegistry(tmp_path / "runtime-markets.sqlite"),
        polling_registry=ProviderPollingRegistry(tmp_path / "polling.sqlite"),
        adapters=(),
        intervals_seconds={},
        policy=DiscoveryPolicy(authorized_providers=frozenset()),
        observation_ledger=ObservationLedger(tmp_path / "runtime-observations.sqlite"),
        capture_authorizations={"unused": object()},
        clock=lambda: NOW,
    )


def test_startup_recovery_runs_before_supervisor(tmp_path):
    ledger, registry, inbox = stores(tmp_path)
    order = []

    class Runtime:
        def create_supervisor(self, **kwargs):
            order.append("supervisor-created")

            class Supervisor:
                def run(self, stop_signal, *, maximum_cycles=None):
                    order.append("supervisor-run")
                    return "stopped"

            return Supervisor()

    result = run_production_service(
        Runtime(), ledger=ledger, registry=registry, inbox=inbox,
        observation_processor=lambda _row: "stable-contract",
        stop_signal=StopImmediately(), worker_id="startup-worker",
        interval_seconds=60, clock=lambda: NOW,
    )
    assert order == ["supervisor-created", "supervisor-run"]
    assert result.supervisor == "stopped"
    assert result.recovery.observations.failed == 0
    ledger.close()


def test_startup_recovery_failure_prevents_provider_supervisor(tmp_path, monkeypatch):
    import omegaplus_engine.markets.production_service as service

    class FailedObservations:
        failed = 1
        lease_lost = 0

    class NoHandoffFailures:
        failed = 0

    class Recovery:
        observations = FailedObservations()
        training_handoffs = NoHandoffFailures()

    monkeypatch.setattr(service, "run_recovery_cycle", lambda *a, **k: Recovery())

    class Runtime:
        def create_supervisor(self, **kwargs):
            raise AssertionError("provider polling must not start after failed recovery")

    ledger, registry, inbox = stores(tmp_path)
    with pytest.raises(StartupRecoveryError, match="observation_failures=1"):
        run_production_service(
            Runtime(), ledger=ledger, registry=registry, inbox=inbox,
            observation_processor=lambda _row: "stable-contract",
            stop_signal=StopImmediately(), worker_id="startup-worker",
            interval_seconds=60, clock=lambda: NOW,
        )
    ledger.close()


def test_startup_rejects_naive_clock_before_recovery(tmp_path):
    ledger, registry, inbox = stores(tmp_path)

    class Runtime:
        def create_supervisor(self, **kwargs):
            raise AssertionError("must not create supervisor")

    with pytest.raises(ValueError, match="timezone-aware"):
        run_production_service(
            Runtime(), ledger=ledger, registry=registry, inbox=inbox,
            observation_processor=lambda _row: "stable-contract",
            stop_signal=StopImmediately(), worker_id="startup-worker",
            interval_seconds=60, clock=lambda: datetime(2026, 12, 18, 12),
        )
    ledger.close()
