from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from omegaplus_engine.data.fixture_binding_registry import FixtureBindingRegistry
from omegaplus_engine.data.prospective_result_worker import ProspectiveResultPollWorker
from omegaplus_engine.data.api_football_result_poller import PROVIDER_ID


BASE = datetime(2026, 12, 21, 8, 0, tzinfo=timezone.utc)


class Clock:
    def __init__(self):
        self.value = BASE

    def __call__(self):
        return self.value

    def advance(self, seconds):
        self.value += timedelta(seconds=seconds)


class FakePoller:
    def __init__(self, ledger, calls):
        self.ledger = ledger
        self.calls = calls

    def poll_fixture(self, provider_fixture_id, *, canonical_fixture_id=None):
        self.calls.append((provider_fixture_id, canonical_fixture_id))
        return SimpleNamespace(result_state="completed", attempts=1)


def approve(registry, provider_fixture_id, canonical_fixture_id):
    registry.record_decision(
        provider_id=PROVIDER_ID,
        provider_fixture_id=provider_fixture_id,
        canonical_fixture_id=canonical_fixture_id,
        decision="approved",
        reviewer="reviewer",
        provenance="verified_official_fixture",
        rationale="Exact provider fixture ID reviewed",
        decided_at=BASE,
    )


def make_worker(tmp_path, clock, calls, *, enabled=True):
    return ProspectiveResultPollWorker(
        binding_database=tmp_path / "bindings.sqlite",
        ledger_database=tmp_path / "polls.sqlite",
        scheduler_database=tmp_path / "scheduler.sqlite",
        interval_seconds=60,
        lease_seconds=120,
        enabled=enabled,
        clock=clock,
        poller_factory=lambda ledger: FakePoller(ledger, calls),
    )


def test_worker_disabled_by_default_does_not_poll(tmp_path):
    clock, calls = Clock(), []
    worker = make_worker(tmp_path, clock, calls, enabled=False)
    result = worker.run_once()
    assert result.status == "disabled_by_configuration"
    assert calls == []


def test_worker_polls_only_explicitly_approved_binding(tmp_path):
    clock, calls = Clock(), []
    registry = FixtureBindingRegistry(tmp_path / "bindings.sqlite")
    approve(registry, "123", "canonical-123")
    registry.record_decision(
        provider_id=PROVIDER_ID,
        provider_fixture_id="456",
        canonical_fixture_id="canonical-456",
        decision="rejected",
        reviewer="reviewer",
        provenance="verified_official_fixture",
        rationale="Conflicting identity",
        decided_at=BASE,
    )
    worker = make_worker(tmp_path, clock, calls)
    result = worker.run_once()
    assert result.status == "polled"
    assert result.provider_fixture_id == "123"
    assert result.canonical_fixture_id == "canonical-123"
    assert calls == [("123", "canonical-123")]


def test_worker_rotates_across_approved_bindings(tmp_path):
    clock, calls = Clock(), []
    registry = FixtureBindingRegistry(tmp_path / "bindings.sqlite")
    approve(registry, "123", "canonical-123")
    approve(registry, "456", "canonical-456")
    worker = make_worker(tmp_path, clock, calls)
    first = worker.run_once()
    clock.advance(60)
    second = worker.run_once()
    assert first.status == second.status == "polled"
    assert {first.provider_fixture_id, second.provider_fixture_id} == {"123", "456"}
    assert len(calls) == 2


def test_revoked_binding_is_not_selected_on_next_run(tmp_path):
    clock, calls = Clock(), []
    registry = FixtureBindingRegistry(tmp_path / "bindings.sqlite")
    approve(registry, "123", "canonical-123")
    worker = make_worker(tmp_path, clock, calls)
    first = worker.run_once()
    assert first.status == "polled"
    clock.advance(60)
    registry.record_decision(
        provider_id=PROVIDER_ID,
        provider_fixture_id="123",
        canonical_fixture_id="canonical-123",
        decision="revoked",
        reviewer="reviewer-2",
        provenance="manual_recheck",
        rationale="Binding withdrawn",
        decided_at=clock(),
    )
    second = worker.run_once()
    assert second.status == "no_approved_bindings"
    assert calls == [("123", "canonical-123")]


def test_worker_persists_rotation_across_process_restart(tmp_path):
    clock, calls = Clock(), []
    registry = FixtureBindingRegistry(tmp_path / "bindings.sqlite")
    approve(registry, "123", "canonical-123")
    approve(registry, "456", "canonical-456")
    first_worker = make_worker(tmp_path, clock, calls)
    first = first_worker.run_once()
    clock.advance(60)
    restarted_worker = make_worker(tmp_path, clock, calls)
    second = restarted_worker.run_once()
    assert first.provider_fixture_id != second.provider_fixture_id
    assert len(calls) == 2


def test_worker_does_not_finish_or_report_success_after_lease_loss(tmp_path):
    clock, calls = Clock(), []
    registry = FixtureBindingRegistry(tmp_path / "bindings.sqlite")
    approve(registry, "123", "canonical-123")

    class SlowPoller(FakePoller):
        def poll_fixture(self, provider_fixture_id, *, canonical_fixture_id=None):
            self.calls.append((provider_fixture_id, canonical_fixture_id))
            clock.advance(121)
            return SimpleNamespace(result_state="completed", attempts=1)

    worker = ProspectiveResultPollWorker(
        binding_database=tmp_path / "bindings.sqlite",
        ledger_database=tmp_path / "polls.sqlite",
        scheduler_database=tmp_path / "scheduler.sqlite",
        interval_seconds=60,
        lease_seconds=120,
        enabled=True,
        clock=clock,
        poller_factory=lambda ledger: SlowPoller(ledger, calls),
    )
    result = worker.run_once()
    assert result.status == "lease_lost_after_poll"
    assert result.error_code == "lease_lost_after_poll"
    assert calls == [("123", "canonical-123")]


def test_two_workers_cannot_poll_same_provider_concurrently(tmp_path):
    from threading import Event, Thread

    clock, calls = Clock(), []
    registry = FixtureBindingRegistry(tmp_path / "bindings.sqlite")
    approve(registry, "123", "canonical-123")
    entered_poll = Event()
    release_poll = Event()

    class BlockingPoller(FakePoller):
        def poll_fixture(self, provider_fixture_id, *, canonical_fixture_id=None):
            self.calls.append((provider_fixture_id, canonical_fixture_id))
            entered_poll.set()
            assert release_poll.wait(timeout=5)
            return SimpleNamespace(result_state="completed", attempts=1)

    def build_worker():
        return ProspectiveResultPollWorker(
            binding_database=tmp_path / "bindings.sqlite",
            ledger_database=tmp_path / "polls.sqlite",
            scheduler_database=tmp_path / "scheduler.sqlite",
            interval_seconds=60,
            lease_seconds=120,
            enabled=True,
            clock=clock,
            poller_factory=lambda ledger: BlockingPoller(ledger, calls),
        )

    first_worker, second_worker = build_worker(), build_worker()
    first_result = []
    thread = Thread(target=lambda: first_result.append(first_worker.run_once()))
    thread.start()
    try:
        assert entered_poll.wait(timeout=5)
        second_result = second_worker.run_once()
        assert second_result.status == "not_due_or_lease_held"
        assert calls == [("123", "canonical-123")]
    finally:
        release_poll.set()
        thread.join(timeout=5)

    assert not thread.is_alive()
    assert first_result[0].status == "polled"
    assert len(calls) == 1


def test_malformed_provider_response_is_not_reported_as_success(tmp_path):
    clock, calls = Clock(), []
    registry = FixtureBindingRegistry(tmp_path / "bindings.sqlite")
    approve(registry, "123", "canonical-123")

    class MalformedResponsePoller(FakePoller):
        def poll_fixture(self, provider_fixture_id, *, canonical_fixture_id=None):
            self.calls.append((provider_fixture_id, canonical_fixture_id))
            return SimpleNamespace(result_state="poll_error", attempts=1)

    worker = ProspectiveResultPollWorker(
        binding_database=tmp_path / "bindings.sqlite",
        ledger_database=tmp_path / "polls.sqlite",
        scheduler_database=tmp_path / "scheduler.sqlite",
        interval_seconds=60,
        lease_seconds=120,
        enabled=True,
        clock=clock,
        poller_factory=lambda ledger: MalformedResponsePoller(ledger, calls),
    )
    result = worker.run_once()
    assert result.status == "poll_failed"
    assert result.error_code == "prospective_result_poll_error"
    assert result.attempts == 1
    assert calls == [("123", "canonical-123")]


def test_integrity_response_quarantines_provider_feed(tmp_path):
    clock, calls = Clock(), []
    registry = FixtureBindingRegistry(tmp_path / "bindings.sqlite")
    approve(registry, "123", "canonical-123")

    class IntegrityFailurePoller(FakePoller):
        def poll_fixture(self, provider_fixture_id, *, canonical_fixture_id=None):
            self.calls.append((provider_fixture_id, canonical_fixture_id))
            return SimpleNamespace(
                result_state="poll_error", attempts=1, error_code="fixture_identity_mismatch"
            )

    worker = ProspectiveResultPollWorker(
        binding_database=tmp_path / "bindings.sqlite",
        ledger_database=tmp_path / "polls.sqlite",
        scheduler_database=tmp_path / "scheduler.sqlite",
        interval_seconds=60,
        lease_seconds=120,
        enabled=True,
        clock=clock,
        poller_factory=lambda ledger: IntegrityFailurePoller(ledger, calls),
    )
    result = worker.run_once()
    assert result.status == "quarantined"
    assert result.error_code == "fixture_identity_mismatch"
    state = worker.polling.health(PROVIDER_ID)
    assert state["quarantined_at"] is not None
    assert state["quarantine_reason"] == "fixture_identity_mismatch"
    assert worker.polling.events(PROVIDER_ID)[-1]["event_type"] == "quarantined"
    assert calls == [("123", "canonical-123")]


def test_transient_transport_error_does_not_quarantine_provider(tmp_path):
    clock, calls = Clock(), []
    registry = FixtureBindingRegistry(tmp_path / "bindings.sqlite")
    approve(registry, "123", "canonical-123")

    class TransientFailurePoller(FakePoller):
        def poll_fixture(self, provider_fixture_id, *, canonical_fixture_id=None):
            self.calls.append((provider_fixture_id, canonical_fixture_id))
            return SimpleNamespace(
                result_state="poll_error", attempts=1, error_code="transport_TimeoutError"
            )

    worker = ProspectiveResultPollWorker(
        binding_database=tmp_path / "bindings.sqlite",
        ledger_database=tmp_path / "polls.sqlite",
        scheduler_database=tmp_path / "scheduler.sqlite",
        interval_seconds=60,
        lease_seconds=120,
        enabled=True,
        clock=clock,
        poller_factory=lambda ledger: TransientFailurePoller(ledger, calls),
    )
    result = worker.run_once()
    assert result.status == "poll_failed"
    state = worker.polling.health(PROVIDER_ID)
    assert state["quarantined_at"] is None
    assert state["consecutive_failures"] == 1
    assert calls == [("123", "canonical-123")]
