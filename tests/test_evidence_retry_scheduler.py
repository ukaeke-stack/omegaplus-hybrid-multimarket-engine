from datetime import datetime, timedelta, timezone
from hashlib import sha256
import sqlite3

import pytest

from omegaplus_engine.markets.controlled_evidence_transport import (
    ControlledEvidenceTransport, EvidenceTransportPolicy, TransportResponse,
)
from omegaplus_engine.markets.provider_candidate_registry import ProviderCandidateRegistry
from omegaplus_engine.markets.provider_evidence_verification import EvidenceProbe
from omegaplus_engine.markets.provider_sources import ProviderSourceCandidate

NOW = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)
DOCS = "https://provider.example/docs"
TERMS = "https://provider.example/terms"
BODY = b"provider terms v1"


def registry_at(path):
    registry = ProviderCandidateRegistry(path)
    registry.record_discovery(ProviderSourceCandidate(
        provider_id="provider-a", display_name="Provider A",
        discovery_reference="https://directory.example/provider-a",
        official_api_documentation=DOCS, terms_reference=TERMS,
    ), discovered_at_utc=NOW)
    return registry


def transport_for(response):
    return ControlledEvidenceTransport(
        EvidenceTransportPolicy(
            permitted_hosts=frozenset({"provider.example"}),
            min_host_interval_seconds=1,
        ),
        lambda url, **kwargs: response(url),
    )


def test_transient_failure_is_audited_and_retry_persisted_atomically(tmp_path):
    registry = registry_at(tmp_path / "registry.sqlite")
    baseline = sha256(BODY).hexdigest()
    registry.approve_evidence_baseline(
        "provider-a", evidence_kind="terms", evidence_url=TERMS,
        content_fingerprint=baseline, reviewer_id="reviewer-1",
        reason="Reviewed terms baseline.", approved_at_utc=NOW,
    )
    transport = transport_for(
        lambda url: TransportResponse(url, 503, "text/plain", b"temporarily unavailable")
    )
    result = transport.verify_once(TERMS, baseline_fingerprint=baseline, now_utc=NOW)
    persisted = registry.record_evidence_transport_result(
        "provider-a", evidence_kind="terms", transport=result, checked_at_utc=NOW,
    )
    assert persisted["outcome"] == "unavailable"
    assert persisted["retry_state"] == "scheduled"
    assert persisted["retry_eligible_at_utc"]
    assert registry.due_evidence_retries(now_utc=NOW) == ()
    due = registry.due_evidence_retries(
        now_utc=datetime.fromisoformat(persisted["retry_eligible_at_utc"])
    )
    assert len(due) == 1 and due[0]["provider_id"] == "provider-a"


def test_changed_evidence_is_blocked_not_scheduled(tmp_path):
    registry = registry_at(tmp_path / "registry.sqlite")
    registry.approve_evidence_baseline(
        "provider-a", evidence_kind="terms", evidence_url=TERMS,
        content_fingerprint=sha256(BODY).hexdigest(), reviewer_id="reviewer-1",
        reason="Reviewed terms baseline.", approved_at_utc=NOW,
    )
    transport = transport_for(
        lambda url: TransportResponse(url, 200, "text/html", b"replacement terms")
    )
    result = transport.verify_once(
        TERMS, baseline_fingerprint=sha256(BODY).hexdigest(), now_utc=NOW,
    )
    persisted = registry.record_evidence_transport_result(
        "provider-a", evidence_kind="terms", transport=result, checked_at_utc=NOW,
    )
    assert persisted["outcome"] == "changed"
    assert persisted["retry_state"] == "blocked"
    assert registry.due_evidence_retries(now_utc=NOW + timedelta(days=1)) == ()


def test_missing_baseline_never_creates_automatic_retry(tmp_path):
    registry = registry_at(tmp_path / "registry.sqlite")
    transport = transport_for(lambda url: TransportResponse(url, 200, "text/html", BODY))
    result = transport.verify_once(TERMS, baseline_fingerprint=None, now_utc=NOW)
    persisted = registry.record_evidence_transport_result(
        "provider-a", evidence_kind="terms", transport=result, checked_at_utc=NOW,
    )
    assert persisted["outcome"] == "baseline_required"
    assert persisted["retry_state"] == "blocked"
    assert registry.due_evidence_retries(now_utc=NOW + timedelta(days=1)) == ()


def test_retry_ledger_is_append_only_and_latest_state_wins(tmp_path):
    registry = registry_at(tmp_path / "registry.sqlite")
    registry.approve_evidence_baseline(
        "provider-a", evidence_kind="terms", evidence_url=TERMS,
        content_fingerprint=sha256(BODY).hexdigest(), reviewer_id="reviewer-1",
        reason="Reviewed terms baseline.", approved_at_utc=NOW,
    )
    unavailable = transport_for(
        lambda url: TransportResponse(url, 503, "text/plain", b"busy")
    ).verify_once(TERMS, baseline_fingerprint=sha256(BODY).hexdigest(), now_utc=NOW)
    first = registry.record_evidence_transport_result(
        "provider-a", evidence_kind="terms", transport=unavailable, checked_at_utc=NOW,
    )
    retry_at = datetime.fromisoformat(first["retry_eligible_at_utc"])
    success = transport_for(
        lambda url: TransportResponse(url, 200, "text/html", BODY)
    ).verify_once(TERMS, baseline_fingerprint=sha256(BODY).hexdigest(), now_utc=retry_at,
    )
    second = registry.record_evidence_transport_result(
        "provider-a", evidence_kind="terms", transport=success, checked_at_utc=retry_at,
    )
    assert second["retry_state"] == "completed"
    assert registry.due_evidence_retries(now_utc=retry_at + timedelta(seconds=1)) == ()
    assert len(registry.evidence_retry_history("provider-a")) == 2
    with sqlite3.connect(registry.path) as db:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            db.execute("DELETE FROM provider_evidence_retry_events")


def test_host_rate_limit_deferral_is_persisted_but_policy_rejection_is_blocked(tmp_path):
    registry = registry_at(tmp_path / "registry.sqlite")
    from types import SimpleNamespace
    deferred = SimpleNamespace(
        probe=None, disposition="deferred",
        retry_eligible_at_utc=NOW + timedelta(seconds=60), safe_code="host_rate_limited",
    )
    result = registry.record_evidence_transport_result(
        "provider-a", evidence_kind="terms", transport=deferred, checked_at_utc=NOW,
    )
    assert result["retry_state"] == "scheduled"
    assert len(registry.due_evidence_retries(now_utc=NOW + timedelta(seconds=60))) == 1

    rejected = SimpleNamespace(
        probe=None, disposition="rejected",
        retry_eligible_at_utc=None, safe_code="url_not_permitted",
    )
    result = registry.record_evidence_transport_result(
        "provider-a", evidence_kind="terms", transport=rejected,
        checked_at_utc=NOW + timedelta(seconds=61),
    )
    assert result["retry_state"] == "blocked"
    assert registry.due_evidence_retries(now_utc=NOW + timedelta(days=1)) == ()
