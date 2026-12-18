from datetime import datetime, timezone
from hashlib import sha256
import sqlite3

import pytest

from omegaplus_engine.markets.provider_candidate_registry import ProviderCandidateRegistry
from omegaplus_engine.markets.provider_evidence_verification import EvidenceProbe

NOW = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)
DOCS = "https://provider.example/docs"
TERMS = "https://provider.example/terms"
BODY = b"published provider terms v1"
FINGERPRINT = sha256(BODY).hexdigest()


def add_candidate(registry):
    from omegaplus_engine.markets.provider_sources import ProviderSourceCandidate
    registry.record_discovery(ProviderSourceCandidate(
        provider_id="provider-a", display_name="Provider A",
        discovery_reference="https://directory.example/provider-a",
        official_api_documentation=DOCS, terms_reference=TERMS,
    ), discovered_at_utc=NOW)


def make_probe(url=TERMS, body=BODY, status=200):
    return EvidenceProbe(
        registered_url=url, final_url=url, status_code=status,
        content_type="text/html", body=body,
    )


def test_automated_verification_without_human_baseline_cannot_self_approve(tmp_path):
    registry = ProviderCandidateRegistry(tmp_path / "providers.sqlite")
    add_candidate(registry)
    result = registry.record_automated_evidence_verification(
        "provider-a", evidence_kind="terms", probe=make_probe(),
        checked_at_utc=NOW,
    )
    assert result["outcome"] == "baseline_required"
    assert result["baseline_id"] is None
    assert result["check_id"] is None
    assert registry.evidence_check_history("provider-a") == ()
    assert len(registry.automated_evidence_verification_history("provider-a")) == 1


def test_human_approved_baseline_and_matching_probe_persist_atomically(tmp_path):
    registry = ProviderCandidateRegistry(tmp_path / "providers.sqlite")
    add_candidate(registry)
    baseline_id = registry.approve_evidence_baseline(
        "provider-a", evidence_kind="terms", evidence_url=TERMS,
        content_fingerprint=FINGERPRINT, reviewer_id="human-reviewer-1",
        reason="Reviewed the captured public terms document.",
        approved_at_utc=NOW,
    )
    result = registry.record_automated_evidence_verification(
        "provider-a", evidence_kind="terms", probe=make_probe(),
        checked_at_utc=NOW,
    )
    assert result["outcome"] == "verified_unchanged"
    assert result["baseline_id"] == baseline_id
    assert result["check_id"] is not None
    check = registry.evidence_check_history("provider-a")[-1]
    assert check["reviewer_id"] == "automated-verifier"
    assert check["outcome"] == "verified_unchanged"
    event = registry.automated_evidence_verification_history("provider-a")[-1]
    assert event["content_fingerprint"] == FINGERPRINT
    assert event["baseline_id"] == baseline_id


def test_changed_document_is_atomically_recorded_as_blocking_check(tmp_path):
    registry = ProviderCandidateRegistry(tmp_path / "providers.sqlite")
    add_candidate(registry)
    registry.approve_evidence_baseline(
        "provider-a", evidence_kind="terms", evidence_url=TERMS,
        content_fingerprint=FINGERPRINT, reviewer_id="reviewer",
        reason="Reviewed baseline.", approved_at_utc=NOW,
    )
    result = registry.record_automated_evidence_verification(
        "provider-a", evidence_kind="terms",
        probe=make_probe(body=b"new terms text"), checked_at_utc=NOW,
    )
    assert result["outcome"] == "changed"
    assert registry.evidence_check_history("provider-a")[-1]["outcome"] == "changed"


def test_failed_evidence_check_insert_rolls_back_verification_event(tmp_path):
    registry = ProviderCandidateRegistry(tmp_path / "providers.sqlite")
    add_candidate(registry)
    registry.approve_evidence_baseline(
        "provider-a", evidence_kind="terms", evidence_url=TERMS,
        content_fingerprint=FINGERPRINT, reviewer_id="reviewer",
        reason="Reviewed baseline.", approved_at_utc=NOW,
    )
    with sqlite3.connect(registry.path) as db:
        db.execute("""CREATE TRIGGER force_check_failure BEFORE INSERT ON provider_evidence_checks
                      BEGIN SELECT RAISE(ABORT, 'forced test failure'); END""")
    with pytest.raises(sqlite3.IntegrityError, match="forced test failure"):
        registry.record_automated_evidence_verification(
            "provider-a", evidence_kind="terms", probe=make_probe(),
            checked_at_utc=NOW,
        )
    assert registry.automated_evidence_verification_history("provider-a") == ()
    assert registry.evidence_check_history("provider-a") == ()


def test_baseline_requires_human_reviewer_registered_url_and_valid_fingerprint(tmp_path):
    registry = ProviderCandidateRegistry(tmp_path / "providers.sqlite")
    add_candidate(registry)
    with pytest.raises(ValueError, match="human reviewer"):
        registry.approve_evidence_baseline(
            "provider-a", evidence_kind="terms", evidence_url=TERMS,
            content_fingerprint=FINGERPRINT, reviewer_id="automated-verifier",
            reason="automated", approved_at_utc=NOW,
        )
    with pytest.raises(ValueError, match="registered candidate reference"):
        registry.approve_evidence_baseline(
            "provider-a", evidence_kind="terms", evidence_url="https://other.example/terms",
            content_fingerprint=FINGERPRINT, reviewer_id="reviewer",
            reason="reviewed", approved_at_utc=NOW,
        )
    with pytest.raises(ValueError, match="SHA-256"):
        registry.approve_evidence_baseline(
            "provider-a", evidence_kind="terms", evidence_url=TERMS,
            content_fingerprint="not-a-hash", reviewer_id="reviewer",
            reason="reviewed", approved_at_utc=NOW,
        )


def test_baseline_history_is_append_only(tmp_path):
    registry = ProviderCandidateRegistry(tmp_path / "providers.sqlite")
    add_candidate(registry)
    registry.approve_evidence_baseline(
        "provider-a", evidence_kind="terms", evidence_url=TERMS,
        content_fingerprint=FINGERPRINT, reviewer_id="reviewer",
        reason="reviewed", approved_at_utc=NOW,
    )
    with sqlite3.connect(registry.path) as db:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            db.execute("UPDATE provider_evidence_baselines SET reason='altered'")
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            db.execute("DELETE FROM provider_evidence_baselines")
