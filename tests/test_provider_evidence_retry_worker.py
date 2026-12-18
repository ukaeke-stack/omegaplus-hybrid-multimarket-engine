from datetime import datetime, timedelta, timezone
from hashlib import sha256
import sqlite3

from omegaplus_engine.markets.controlled_evidence_transport import (
    ControlledEvidenceTransport, EvidenceTransportPolicy, TransportResponse,
)
from omegaplus_engine.markets.provider_candidate_registry import ProviderCandidateRegistry
from omegaplus_engine.markets.provider_evidence_retry_worker import EvidenceRetryWorker
from omegaplus_engine.markets.provider_sources import ProviderSourceCandidate

NOW = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)
DOCS = "https://provider.example/docs"
TERMS = "https://provider.example/terms"
BODY = b"provider terms v1"


def approved_registry(path):
    registry = ProviderCandidateRegistry(path)
    registry.record_discovery(ProviderSourceCandidate(
        provider_id="provider-a", display_name="Provider A",
        discovery_reference="https://directory.example/provider-a",
        official_api_documentation=DOCS, terms_reference=TERMS,
        api_access_verified=True, commercial_use_rights_confirmed=True,
        retention_rights_confirmed=True, stable_record_ids=True,
        timezone_aware_kickoff=True,
    ), discovered_at_utc=NOW)
    registry.review(
        "provider-a", decision="approved", reviewer_id="reviewer-1",
        reason="rights reviewed", evidence_references=(DOCS,TERMS),
        reviewed_at_utc=NOW, valid_from_utc=NOW-timedelta(minutes=1),
        valid_until_utc=NOW+timedelta(days=1),
    )
    for kind,url in (("api_documentation",DOCS),("terms",TERMS)):
        registry.record_evidence_check(
            "provider-a",evidence_kind=kind,evidence_url=url,
            outcome="verified_unchanged",reviewer_id="reviewer-1",
            notes="reviewed",checked_at_utc=NOW,
        )
    registry.approve_evidence_baseline(
        "provider-a",evidence_kind="terms",evidence_url=TERMS,
        content_fingerprint=sha256(BODY).hexdigest(),reviewer_id="reviewer-1",
        reason="human-approved baseline",approved_at_utc=NOW,
    )
    registry.record_automated_evidence_verification(
        "provider-a",evidence_kind="terms",
        probe=__import__("omegaplus_engine.markets.provider_evidence_verification",fromlist=["EvidenceProbe"]).EvidenceProbe(
            registered_url=TERMS,final_url=TERMS,status_code=503,
            content_type="text/plain",body=b"busy",
        ),
        checked_at_utc=NOW,retry_eligible_at_utc=NOW+timedelta(seconds=5),
    )
    return registry


def make_transport(status=200, body=BODY):
    return ControlledEvidenceTransport(
        EvidenceTransportPolicy(permitted_hosts=frozenset({"provider.example"})),
        lambda url, **kwargs: TransportResponse(url,status,"text/html" if status == 200 else "text/plain",body),
    )


def test_worker_revalidates_rights_then_completes_and_audits(tmp_path):
    registry = approved_registry(tmp_path/"registry.sqlite")
    calls = []
    worker = EvidenceRetryWorker(
        registry,tmp_path/"worker.sqlite",
        dispatch=lambda retry: (calls.append(retry) or make_transport().verify_once(
            TERMS,baseline_fingerprint=None,now_utc=NOW+timedelta(seconds=5))),
        worker_id="worker-1",clock=lambda:NOW+timedelta(seconds=5),
    )
    result = worker.run_due_once()
    assert result == {"claimed":1,"completed":1,"rescheduled":0,"blocked":0,"skipped":0}
    assert len(calls) == 1
    history = worker.history()
    assert [event["event_type"] for event in history] == ["lease_claimed","completed"]


def test_worker_blocks_dispatch_when_provider_approval_is_revoked(tmp_path):
    registry = approved_registry(tmp_path/"registry.sqlite")
    registry.review(
        "provider-a",decision="revoked",reviewer_id="reviewer-2",
        reason="rights withdrawn",evidence_references=(DOCS,),
        reviewed_at_utc=NOW+timedelta(seconds=1),
    )
    calls = []
    worker = EvidenceRetryWorker(
        registry,tmp_path/"worker.sqlite",dispatch=lambda retry:calls.append(retry),
        worker_id="worker-1",clock=lambda:NOW+timedelta(seconds=5),
    )
    result = worker.run_due_once()
    assert result["blocked"] == 1 and calls == []
    assert worker.history()[-1]["safe_code"] == "provider_permission_or_evidence_gate_failed"


def test_worker_reclaims_expired_lease_and_caps_attempts(tmp_path):
    registry = approved_registry(tmp_path/"registry.sqlite")
    worker_path = tmp_path/"worker.sqlite"
    retry = registry.due_evidence_retries(now_utc=NOW+timedelta(seconds=5))[0]
    with sqlite3.connect(worker_path) as db:
        db.execute(
            """CREATE TABLE evidence_retry_leases (
                retry_event_id INTEGER PRIMARY KEY, provider_id TEXT NOT NULL,
                evidence_kind TEXT NOT NULL, lease_owner TEXT, lease_until_utc TEXT,
                attempt_count INTEGER NOT NULL DEFAULT 0, terminal INTEGER NOT NULL DEFAULT 0
            )"""
        )
        db.execute(
            """CREATE TABLE evidence_retry_worker_events (
                event_id INTEGER PRIMARY KEY AUTOINCREMENT, retry_event_id INTEGER NOT NULL,
                provider_id TEXT NOT NULL, evidence_kind TEXT NOT NULL, event_type TEXT NOT NULL,
                attempt_number INTEGER NOT NULL, worker_id TEXT NOT NULL, safe_code TEXT NOT NULL,
                occurred_at_utc TEXT NOT NULL
            )"""
        )
        db.execute(
            """INSERT INTO evidence_retry_leases
               VALUES(?,?,?,?,?,?,?)""",
            (retry["retry_event_id"],"provider-a","terms","dead-worker",
             (NOW+timedelta(seconds=4)).isoformat(),1,0),
        )
    worker = EvidenceRetryWorker(
        registry,worker_path,
        dispatch=lambda row: make_transport().verify_once(
            TERMS,baseline_fingerprint=None,now_utc=NOW+timedelta(seconds=5)),
        worker_id="worker-2",clock=lambda:NOW+timedelta(seconds=5),
        lease_seconds=1,max_attempts=2,
    )
    result = worker.run_due_once()
    assert result["completed"] == 1
    history = worker.history()
    assert [event["event_type"] for event in history] == ["lease_reclaimed","completed"]
    assert history[0]["attempt_number"] == 2

    # A subsequent retry event has a new ID; this completed event cannot be replayed.
    assert worker.run_due_once()["skipped"] == 1
