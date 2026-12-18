from datetime import datetime, timedelta, timezone
from hashlib import sha256
import sqlite3

import pytest

from omegaplus_engine.markets.provider_candidate_registry import ProviderCandidateRegistry
from omegaplus_engine.markets.provider_sources import ProviderSourceCandidate

NOW = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)
DOCS = "https://provider.example/docs"
TERMS = "https://provider.example/terms"
BODY = b"baseline"


def approved_registry(path):
    registry = ProviderCandidateRegistry(path)
    candidate = ProviderSourceCandidate(
        provider_id="provider-a", display_name="Provider A",
        discovery_reference="https://directory.example/provider-a",
        official_api_documentation=DOCS, terms_reference=TERMS,
        api_access_verified=True, commercial_use_rights_confirmed=True,
        retention_rights_confirmed=True, stable_record_ids=True,
        timezone_aware_kickoff=True,
    )
    registry.record_discovery(candidate, discovered_at_utc=NOW)
    registry.review(
        "provider-a", decision="approved", reviewer_id="reviewer-1",
        reason="Rights verified.", evidence_references=(DOCS, TERMS),
        reviewed_at_utc=NOW, valid_from_utc=NOW,
        valid_until_utc=NOW+timedelta(days=90),
    )
    for kind, url in (("api_documentation", DOCS), ("terms", TERMS)):
        registry.record_evidence_check(
            "provider-a", evidence_kind=kind, evidence_url=url,
            outcome="verified_unchanged", reviewer_id="reviewer-1",
            notes="Human reviewed.", checked_at_utc=NOW,
        )
    registry.record_evidence_transport_result(
        "provider-a", evidence_kind="terms",
        transport=type("Deferred", (), {
            "probe": None, "disposition": "deferred",
            "retry_eligible_at_utc": NOW, "safe_code": "host_rate_limited",
        })(),
        checked_at_utc=NOW-timedelta(seconds=1),
    )
    # Set retry eligibility to the test instant with a durable scheduled event.
    return registry


def test_atomic_claim_prevents_duplicate_worker_dispatch(tmp_path):
    registry = approved_registry(tmp_path / "registry.sqlite")
    claim = registry.claim_due_evidence_retry(now_utc=NOW, lease_owner="worker-a")
    assert claim and claim["attempt_number"] == 1
    assert registry.claim_due_evidence_retry(now_utc=NOW, lease_owner="worker-b") is None
    registry.finish_evidence_retry(
        claim["retry_event_id"], lease_token=claim["lease_token"],
        lease_owner="worker-a", outcome="released", finished_at_utc=NOW,
    )
    assert registry.evidence_retry_lease_history("provider-a")[-1]["event_type"] == "released"


def test_expired_lease_is_reclaimed_and_audited(tmp_path):
    registry = approved_registry(tmp_path / "registry.sqlite")
    first = registry.claim_due_evidence_retry(now_utc=NOW, lease_owner="worker-a", lease_seconds=10)
    reclaimed = registry.claim_due_evidence_retry(
        now_utc=NOW+timedelta(seconds=11), lease_owner="worker-b", lease_seconds=10,
    )
    assert first and reclaimed
    assert reclaimed["retry_event_id"] == first["retry_event_id"]
    assert reclaimed["lease_owner"] == "worker-b"
    assert registry.evidence_retry_lease_history("provider-a")[-1]["event_type"] == "reclaimed"
    with pytest.raises(ValueError, match="missing, expired, or not owned"):
        registry.finish_evidence_retry(
            first["retry_event_id"], lease_token=first["lease_token"],
            lease_owner="worker-a", outcome="completed",
            finished_at_utc=NOW+timedelta(seconds=12),
        )


def test_revoked_approval_blocks_claim(tmp_path):
    registry = approved_registry(tmp_path / "registry.sqlite")
    registry.review(
        "provider-a", decision="revoked", reviewer_id="reviewer-2",
        reason="Rights withdrawn.", evidence_references=(TERMS,),
        reviewed_at_utc=NOW+timedelta(seconds=1),
    )
    assert registry.claim_due_evidence_retry(
        now_utc=NOW+timedelta(seconds=2), lease_owner="worker-a",
    ) is None


def test_retry_worker_uses_injected_dispatch_and_records_completion(tmp_path):
    registry = approved_registry(tmp_path / "registry.sqlite")
    class SuccessfulTransport:
        probe = None
        disposition = "deferred"
        retry_eligible_at_utc = NOW+timedelta(seconds=30)
        safe_code = "host_rate_limited"

    calls = []
    result = registry.run_one_evidence_retry(
        now_utc=NOW, lease_owner="worker-a",
        dispatch=lambda provider, kind, url: (calls.append((provider,kind,url)) or SuccessfulTransport()),
    )
    assert result is not None
    assert calls == [("provider-a", "terms", TERMS)]
    assert result["lease_outcome"] == "released"


def test_retry_lease_ledger_is_append_only_and_does_not_expose_token(tmp_path):
    registry = approved_registry(tmp_path / "registry.sqlite")
    claim = registry.claim_due_evidence_retry(now_utc=NOW, lease_owner="worker-a")
    assert claim
    history = registry.evidence_retry_lease_history("provider-a")
    assert "lease_token" not in history[0]
    with sqlite3.connect(registry.path) as db:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            db.execute("DELETE FROM provider_evidence_retry_lease_events")


def test_simultaneous_workers_cannot_claim_the_same_retry(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    path = tmp_path / "registry.sqlite"
    setup = approved_registry(path)
    workers = [ProviderCandidateRegistry(path), ProviderCandidateRegistry(path)]
    barrier = Barrier(2)

    def claim(index):
        barrier.wait(timeout=5)
        return workers[index].claim_due_evidence_retry(
            now_utc=NOW, lease_owner=f"parallel-worker-{index}",
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        claims = list(pool.map(claim, (0, 1)))

    successful = [claim for claim in claims if claim is not None]
    assert len(successful) == 1
    assert successful[0]["attempt_number"] == 1
    assert len(setup.evidence_retry_lease_history("provider-a")) == 1


def test_expired_lease_recovers_after_registry_process_restart(tmp_path):
    path = tmp_path / "registry.sqlite"
    first_process = approved_registry(path)
    claim = first_process.claim_due_evidence_retry(
        now_utc=NOW, lease_owner="process-before-crash", lease_seconds=10,
    )
    assert claim is not None

    restarted_process = ProviderCandidateRegistry(path)
    recovered = restarted_process.claim_due_evidence_retry(
        now_utc=NOW + timedelta(seconds=11),
        lease_owner="process-after-restart", lease_seconds=10,
    )
    assert recovered is not None
    assert recovered["retry_event_id"] == claim["retry_event_id"]
    assert recovered["attempt_number"] == 2
    assert [
        event["event_type"]
        for event in restarted_process.evidence_retry_lease_history("provider-a")
    ] == ["claimed", "reclaimed"]


def test_max_attempts_blocks_retry_without_another_dispatch(tmp_path):
    registry = approved_registry(tmp_path / "registry.sqlite")
    first = registry.claim_due_evidence_retry(
        now_utc=NOW, lease_owner="worker-a", max_attempts=2,
    )
    assert first is not None
    registry.finish_evidence_retry(
        first["retry_event_id"], lease_token=first["lease_token"],
        lease_owner="worker-a", outcome="released", finished_at_utc=NOW,
    )
    second = registry.claim_due_evidence_retry(
        now_utc=NOW, lease_owner="worker-b", max_attempts=2,
    )
    assert second is not None
    registry.finish_evidence_retry(
        second["retry_event_id"], lease_token=second["lease_token"],
        lease_owner="worker-b", outcome="released", finished_at_utc=NOW,
    )

    assert registry.claim_due_evidence_retry(
        now_utc=NOW, lease_owner="worker-c", max_attempts=2,
    ) is None
    history = registry.evidence_retry_history("provider-a")
    assert history[-1]["state"] == "blocked"
    assert history[-1]["reason_code"] == "maximum_attempts_reached"


def test_dispatch_exception_is_sanitized_and_lease_is_closed(tmp_path):
    registry = approved_registry(tmp_path / "registry.sqlite")
    result = registry.run_one_evidence_retry(
        now_utc=NOW, lease_owner="worker-a",
        dispatch=lambda *_: (_ for _ in ()).throw(RuntimeError("secret response token")),
    )
    assert result["lease_outcome"] == "worker_error"
    assert result["error_code"] == "RuntimeError"
    assert "secret response token" not in str(result)
    assert registry.evidence_retry_lease_history("provider-a")[-1]["event_type"] == "worker_error"


def test_retry_after_worker_error_is_a_new_claim_not_a_lease_reclaim(tmp_path):
    registry = approved_registry(tmp_path / "registry.sqlite")
    failed = registry.run_one_evidence_retry(
        now_utc=NOW, lease_owner="worker-a",
        dispatch=lambda *_: (_ for _ in ()).throw(RuntimeError("temporary failure")),
    )
    assert failed["lease_outcome"] == "worker_error"

    class DeferredAgain:
        probe = None
        disposition = "deferred"
        retry_eligible_at_utc = NOW + timedelta(seconds=60)
        safe_code = "host_rate_limited"

    retried = registry.run_one_evidence_retry(
        now_utc=NOW, lease_owner="worker-b",
        dispatch=lambda *_: DeferredAgain(),
    )
    assert retried["lease_outcome"] == "released"
    assert [
        event["event_type"]
        for event in registry.evidence_retry_lease_history("provider-a")
    ] == ["claimed", "worker_error", "claimed", "released"]


def test_lease_is_expired_at_exact_expiry_timestamp(tmp_path):
    registry = approved_registry(tmp_path / "registry.sqlite")
    claim = registry.claim_due_evidence_retry(
        now_utc=NOW, lease_owner="worker-a", lease_seconds=10,
    )
    assert claim is not None
    with pytest.raises(ValueError, match="missing, expired, or not owned"):
        registry.finish_evidence_retry(
            claim["retry_event_id"], lease_token=claim["lease_token"],
            lease_owner="worker-a", outcome="completed",
            finished_at_utc=NOW + timedelta(seconds=10),
        )
    recovered = registry.claim_due_evidence_retry(
        now_utc=NOW + timedelta(seconds=10), lease_owner="worker-b",
    )
    assert recovered is not None
    assert recovered["attempt_number"] == 2



def test_retry_queue_health_is_read_only_and_reports_due_and_fresh_evidence(tmp_path):
    registry = approved_registry(tmp_path / "registry.sqlite")
    before = registry.evidence_retry_history("provider-a")
    first = registry.evidence_retry_queue_health(now_utc=NOW)
    second = registry.evidence_retry_queue_health(now_utc=NOW)
    assert first == second
    assert first["counts"]["scheduled_due"] == 1
    assert first["counts"]["stale_or_missing_evidence"] == 0
    terms = next(item for item in first["items"] if item["evidence_kind"] == "terms")
    assert terms["retry_state"] == "scheduled"
    assert terms["evidence_status"] == "fresh"
    assert registry.evidence_retry_history("provider-a") == before


def test_retry_queue_health_distinguishes_active_and_expired_lease(tmp_path):
    registry = approved_registry(tmp_path / "registry.sqlite")
    claim = registry.claim_due_evidence_retry(
        now_utc=NOW, lease_owner="health-worker", lease_seconds=30
    )
    assert claim is not None
    active = registry.evidence_retry_queue_health(now_utc=NOW)
    terms = next(item for item in active["items"] if item["evidence_kind"] == "terms")
    assert terms["lease_state"] == "active"
    expired = registry.evidence_retry_queue_health(now_utc=NOW + timedelta(seconds=30))
    terms_expired = next(item for item in expired["items"] if item["evidence_kind"] == "terms")
    assert terms_expired["lease_state"] == "expired"
    assert expired["counts"]["expired_leases"] == 1


def test_queue_health_retains_repeated_worker_failures_after_later_claim(tmp_path):
    registry = approved_registry(tmp_path / "registry.sqlite")
    for worker in ("worker-a", "worker-b"):
        result = registry.run_one_evidence_retry(
            now_utc=NOW, lease_owner=worker,
            dispatch=lambda *_: (_ for _ in ()).throw(RuntimeError("transient")),
        )
        assert result["lease_outcome"] == "worker_error"

    class Deferred:
        probe = None
        disposition = "deferred"
        retry_eligible_at_utc = NOW + timedelta(seconds=60)
        safe_code = "host_rate_limited"

    result = registry.run_one_evidence_retry(
        now_utc=NOW, lease_owner="worker-c", dispatch=lambda *_: Deferred(),
    )
    assert result["lease_outcome"] == "released"

    health = registry.evidence_retry_queue_health(now_utc=NOW)
    retried_item = next(item for item in health["items"] if item["worker_error_count"] == 2)
    assert retried_item["lease_state"] == "released"
    assert retried_item["worker_error_count"] == 2
    assert retried_item["repeated_worker_failure"] is True
    assert health["counts"]["repeated_failures"] == 1
    assert health["counts"]["worker_errors"] == 2
    assert health["counts"]["latest_worker_error_leases"] == 0



def test_human_recovery_requeues_blocked_retry_without_resetting_attempts(tmp_path):
    registry = approved_registry(tmp_path / "registry.sqlite")

    class Rejected:
        probe = None
        disposition = "rejected"
        retry_eligible_at_utc = None
        safe_code = "policy_rejected"

    registry.record_evidence_transport_result(
        "provider-a", evidence_kind="terms", transport=Rejected(),
        checked_at_utc=NOW,
    )
    with pytest.raises(ValueError, match="human reviewer"):
        registry.recover_blocked_evidence_retry(
            "provider-a", evidence_kind="terms", reviewer_id="automated-worker",
            reason="retry it", evidence_references=(TERMS,), now_utc=NOW,
            retry_eligible_at_utc=NOW + timedelta(minutes=5),
        )
    recovered_id = registry.recover_blocked_evidence_retry(
        "provider-a", evidence_kind="terms", reviewer_id="reviewer-2",
        reason="Reviewed the updated provider policy and confirmed retry is appropriate.",
        evidence_references=(TERMS, "review-ticket-42"), now_utc=NOW,
        retry_eligible_at_utc=NOW + timedelta(minutes=5),
    )
    history = registry.evidence_retry_recovery_history("provider-a")
    assert recovered_id == history[0]["new_retry_event_id"]
    assert history[0]["prior_retry_event_id"] < recovered_id
    assert history[0]["reviewer_id"] == "reviewer-2"
    assert history[0]["evidence_references"] == (TERMS, "review-ticket-42")
    assert registry.evidence_retry_history("provider-a")[-1]["state"] == "scheduled"
    assert registry.due_evidence_retries(now_utc=NOW + timedelta(minutes=5))


def test_human_recovery_cannot_bypass_revoked_approval_or_retry_ceiling(tmp_path):
    registry = approved_registry(tmp_path / "registry.sqlite")

    class Rejected:
        probe = None
        disposition = "rejected"
        retry_eligible_at_utc = None
        safe_code = "policy_rejected"

    registry.record_evidence_transport_result(
        "provider-a", evidence_kind="terms", transport=Rejected(),
        checked_at_utc=NOW,
    )
    registry.review(
        "provider-a", decision="revoked", reviewer_id="reviewer-2",
        reason="Provider rights withdrawn.", evidence_references=(TERMS,),
        reviewed_at_utc=NOW + timedelta(seconds=1),
    )
    with pytest.raises(ValueError, match="current bounded provider rights approval"):
        registry.recover_blocked_evidence_retry(
            "provider-a", evidence_kind="terms", reviewer_id="reviewer-3",
            reason="Attempt recovery.", evidence_references=(TERMS,),
            now_utc=NOW + timedelta(seconds=2),
            retry_eligible_at_utc=NOW + timedelta(minutes=5),
        )


def test_human_recovery_cannot_reset_cumulative_attempt_ceiling(tmp_path):
    registry = approved_registry(tmp_path / "registry.sqlite")
    claim = registry.claim_due_evidence_retry(
        now_utc=NOW, lease_owner="worker-a", max_attempts=1,
    )
    assert claim is not None
    registry.finish_evidence_retry(
        claim["retry_event_id"], lease_token=claim["lease_token"],
        lease_owner="worker-a", outcome="blocked", finished_at_utc=NOW,
    )

    class Rejected:
        probe = None
        disposition = "rejected"
        retry_eligible_at_utc = None
        safe_code = "policy_rejected"

    registry.record_evidence_transport_result(
        "provider-a", evidence_kind="terms", transport=Rejected(),
        checked_at_utc=NOW,
    )
    with pytest.raises(ValueError, match="attempt ceiling reached"):
        registry.recover_blocked_evidence_retry(
            "provider-a", evidence_kind="terms", reviewer_id="reviewer-2",
            reason="Attempt recovery after reviewing evidence.",
            evidence_references=(TERMS,), now_utc=NOW,
            retry_eligible_at_utc=NOW + timedelta(minutes=5), max_attempts=1,
        )


def test_human_recovery_rejects_an_active_retry_lease(tmp_path):
    registry = approved_registry(tmp_path / "registry.sqlite")
    claim = registry.claim_due_evidence_retry(
        now_utc=NOW, lease_owner="worker-a", lease_seconds=300,
    )
    assert claim is not None

    class Rejected:
        probe = None
        disposition = "rejected"
        retry_eligible_at_utc = None
        safe_code = "policy_rejected"

    registry.record_evidence_transport_result(
        "provider-a", evidence_kind="terms", transport=Rejected(),
        checked_at_utc=NOW,
    )
    with pytest.raises(ValueError, match="active retry lease"):
        registry.recover_blocked_evidence_retry(
            "provider-a", evidence_kind="terms", reviewer_id="reviewer-2",
            reason="Attempt recovery while prior worker still owns lease.",
            evidence_references=(TERMS,), now_utc=NOW,
            retry_eligible_at_utc=NOW + timedelta(minutes=5),
        )
