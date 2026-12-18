from datetime import datetime, timezone

import pytest

from omegaplus_engine.markets.provider_sources import ProviderSourceCandidate, RightsStatus
from omegaplus_engine.markets.provider_candidate_registry import ProviderCandidateRegistry


NOW = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)


def candidate(**changes):
    values = dict(
        provider_id="feed-a",
        display_name="Feed A",
        discovery_reference="https://directory.example/feed-a",
        official_api_documentation="https://feed.example/docs",
        terms_reference="https://feed.example/terms",
    )
    values.update(changes)
    return ProviderSourceCandidate(**values)



def record_fresh_evidence(registry, provider_id="feed-a", checked_at=NOW):
    for kind, url in (
        ("api_documentation", "https://feed.example/docs"),
        ("terms", "https://feed.example/terms"),
    ):
        registry.record_evidence_check(
            provider_id, evidence_kind=kind, evidence_url=url,
            outcome="verified_unchanged", reviewer_id="reviewer-7",
            notes="Manually reviewed registered evidence.", checked_at_utc=checked_at,
        )

def test_discovery_is_durable_and_idempotent(tmp_path):
    path = tmp_path / "providers.sqlite"
    registry = ProviderCandidateRegistry(path)
    assert registry.record_discovery(candidate(), discovered_at_utc=NOW)
    assert not registry.record_discovery(candidate(), discovered_at_utc=NOW)
    restored = ProviderCandidateRegistry(path).get_candidate("feed-a")
    assert restored["current_decision"] == "unreviewed"
    assert registry.eligible_providers(purpose="live_capture", now_utc=NOW) == ()


def test_discovery_cannot_insert_preapproved_candidate(tmp_path):
    registry = ProviderCandidateRegistry(tmp_path / "providers.sqlite")
    with pytest.raises(ValueError, match="unreviewed"):
        registry.record_discovery(
            candidate(rights_status=RightsStatus.APPROVED, approved_by="admin", reviewed_at=NOW),
            discovered_at_utc=NOW,
        )


def test_review_requires_discovered_candidate_and_evidence(tmp_path):
    registry = ProviderCandidateRegistry(tmp_path / "providers.sqlite")
    with pytest.raises(KeyError):
        registry.review(
            "missing", decision="approved", reviewer_id="admin", reason="checked",
            evidence_references=("https://evidence.example/review",), reviewed_at_utc=NOW,
            valid_from_utc=NOW, valid_until_utc=datetime(2027, 1, 1, tzinfo=timezone.utc),
        )
    registry.record_discovery(candidate(), discovered_at_utc=NOW)
    with pytest.raises(ValueError, match="evidence"):
        registry.review(
            "feed-a", decision="approved", reviewer_id="admin", reason="checked",
            evidence_references=(), reviewed_at_utc=NOW,
        )


def test_approval_is_separate_from_historical_benchmark_eligibility(tmp_path):
    registry = ProviderCandidateRegistry(tmp_path / "providers.sqlite")
    source = candidate(
        api_access_verified=True, commercial_use_rights_confirmed=True,
        retention_rights_confirmed=True, stable_record_ids=True,
        timezone_aware_kickoff=True,
    )
    registry.record_discovery(source, discovered_at_utc=NOW)
    registry.review(
        "feed-a", decision="approved", reviewer_id="reviewer-7",
        reason="API access and commercial retention rights verified",
        evidence_references=("https://feed.example/docs", "https://feed.example/terms"),
        reviewed_at_utc=NOW, valid_from_utc=NOW, valid_until_utc=datetime(2027, 1, 1, tzinfo=timezone.utc),
    )
    record_fresh_evidence(registry)
    assert registry.eligible_providers(purpose="live_capture", now_utc=NOW) == ("feed-a",)
    assert registry.eligible_providers(purpose="historical_benchmark", now_utc=NOW) == ()


def test_revocation_supersedes_approval_and_preserves_history(tmp_path):
    registry = ProviderCandidateRegistry(tmp_path / "providers.sqlite")
    source = candidate(
        api_access_verified=True, commercial_use_rights_confirmed=True,
        retention_rights_confirmed=True, stable_record_ids=True,
        timezone_aware_kickoff=True,
    )
    registry.record_discovery(source, discovered_at_utc=NOW)
    common = dict(
        provider_id="feed-a", reviewer_id="reviewer-7",
        evidence_references=("https://evidence.example/rights",), reviewed_at_utc=NOW,
        valid_from_utc=NOW, valid_until_utc=datetime(2027, 1, 1, tzinfo=timezone.utc),
    )
    registry.review(
        decision="approved", reason="rights verified", **common
    )
    registry.review(
        decision="revoked", reason="rights withdrawn",
        provider_id=common["provider_id"], reviewer_id=common["reviewer_id"],
        evidence_references=common["evidence_references"], reviewed_at_utc=NOW,
    )
    assert registry.eligible_providers(purpose="live_capture", now_utc=NOW) == ()
    history = registry.review_history("feed-a")
    assert [event["decision"] for event in history] == ["approved", "revoked"]
    assert history[0]["reviewer_id"] == "reviewer-7"


def test_review_history_is_append_only(tmp_path):
    import sqlite3

    registry = ProviderCandidateRegistry(tmp_path / "providers.sqlite")
    registry.record_discovery(candidate(), discovered_at_utc=NOW)
    registry.review(
        "feed-a", decision="rejected", reviewer_id="reviewer",
        reason="insufficient rights evidence",
        evidence_references=("https://evidence.example/terms",),
        reviewed_at_utc=NOW,
    )
    with sqlite3.connect(registry.path) as db:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            db.execute("UPDATE provider_review_events SET reason='changed' WHERE event_id=1")

def test_approval_requires_validity_bounds_and_expires(tmp_path):
    registry = ProviderCandidateRegistry(tmp_path / "providers.sqlite")
    source = candidate(
        api_access_verified=True, commercial_use_rights_confirmed=True,
        retention_rights_confirmed=True, stable_record_ids=True,
        timezone_aware_kickoff=True,
    )
    registry.record_discovery(source, discovered_at_utc=NOW)
    with pytest.raises(ValueError, match="validity bounds"):
        registry.review(
            "feed-a", decision="approved", reviewer_id="reviewer",
            reason="reviewed", evidence_references=("https://feed.example/terms",),
            reviewed_at_utc=NOW,
        )
    registry.review(
        "feed-a", decision="approved", reviewer_id="reviewer",
        reason="reviewed", evidence_references=("https://feed.example/terms",),
        reviewed_at_utc=NOW, valid_from_utc=NOW,
        valid_until_utc=datetime(2026, 12, 19, tzinfo=timezone.utc),
    )
    record_fresh_evidence(registry)
    assert registry.eligible_providers(purpose="live_capture", now_utc=NOW) == ("feed-a",)
    after_expiry = datetime(2026, 12, 20, tzinfo=timezone.utc)
    assert registry.eligible_providers(purpose="live_capture", now_utc=after_expiry) == ()



def test_revocation_survives_registry_restart(tmp_path):
    path = tmp_path / "providers.sqlite"
    first_process = ProviderCandidateRegistry(path)
    source = candidate(
        api_access_verified=True, commercial_use_rights_confirmed=True,
        retention_rights_confirmed=True, stable_record_ids=True,
        timezone_aware_kickoff=True,
    )
    first_process.record_discovery(source, discovered_at_utc=NOW)
    review_args = dict(
        provider_id="feed-a", reviewer_id="reviewer-7",
        evidence_references=("https://feed.example/terms",),
        reviewed_at_utc=NOW, valid_from_utc=NOW,
        valid_until_utc=datetime(2027, 1, 1, tzinfo=timezone.utc),
    )
    first_process.review(
        decision="approved", reason="rights verified", **review_args
    )
    first_process.review(
        provider_id="feed-a", decision="revoked", reviewer_id="reviewer-7",
        reason="rights withdrawn", evidence_references=("https://feed.example/terms",),
        reviewed_at_utc=NOW,
    )

    restarted_process = ProviderCandidateRegistry(path)
    assert restarted_process.eligible_providers(
        purpose="live_capture", now_utc=NOW
    ) == ()
    assert [event["decision"] for event in restarted_process.review_history("feed-a")] == [
        "approved", "revoked"
    ]
    assert restarted_process.get_candidate("feed-a")["current_decision"] == "revoked"
