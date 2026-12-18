from datetime import datetime, timezone

import pytest

from omegaplus_engine.markets.candidate_intake import (
    discover_and_record_provider_candidates,
)
from omegaplus_engine.markets.provider_candidate_registry import ProviderCandidateRegistry
from omegaplus_engine.markets.provider_sources import ProviderSourceCandidate, RightsStatus


NOW = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)


def candidate(provider_id="provider-a", **changes):
    values = dict(
        provider_id=provider_id,
        display_name="Provider A",
        discovery_reference="https://directory.example/provider-a",
        official_api_documentation="https://provider.example/docs",
        terms_reference="https://provider.example/terms",
    )
    values.update(changes)
    return ProviderSourceCandidate(**values)


class SearchAdapter:
    adapter_id = "public-provider-directory"

    def __init__(self, candidates):
        self.candidates = tuple(candidates)
        self.calls = []

    def search_candidates(self, query):
        self.calls.append(query)
        return self.candidates


def test_discovery_persists_unreviewed_candidates_and_is_idempotent(tmp_path):
    registry = ProviderCandidateRegistry(tmp_path / "providers.sqlite")
    adapter = SearchAdapter([candidate(), candidate("provider-b")])
    first = discover_and_record_provider_candidates(
        [adapter], registry, queries=("football data API", "sports results API"),
        discovered_at_utc=NOW,
    )
    assert first.discovered_count == 2
    assert first.inserted_count == 2
    assert first.unchanged_count == 0
    assert adapter.calls == ["football data API", "sports results API"]
    assert registry.eligible_providers(purpose="live_capture", now_utc=NOW) == ()

    restarted = ProviderCandidateRegistry(registry.path)
    second = discover_and_record_provider_candidates(
        [SearchAdapter([candidate(), candidate("provider-b")])],
        restarted, queries=("football data API",), discovered_at_utc=NOW,
    )
    assert second.inserted_count == 0
    assert second.unchanged_count == 2
    assert restarted.get_candidate("provider-a")["current_decision"] == "unreviewed"


def test_discovery_rejects_conflicting_same_provider_before_writes(tmp_path):
    registry = ProviderCandidateRegistry(tmp_path / "providers.sqlite")
    conflicting = candidate(display_name="Different identity claim")
    with pytest.raises(ValueError, match="conflicting evidence"):
        discover_and_record_provider_candidates(
            [SearchAdapter([candidate(), conflicting])], registry,
            queries=("football data API",), discovered_at_utc=NOW,
        )
    assert registry.get_candidate("provider-a") is None


def test_discovery_rejects_changed_existing_evidence_without_overwrite(tmp_path):
    registry = ProviderCandidateRegistry(tmp_path / "providers.sqlite")
    registry.record_discovery(candidate(), discovered_at_utc=NOW)
    changed = candidate(display_name="Changed provider name")
    with pytest.raises(ValueError, match="different evidence"):
        discover_and_record_provider_candidates(
            [SearchAdapter([changed])], registry,
            queries=("football data API",), discovered_at_utc=NOW,
        )
    assert registry.get_candidate("provider-a")["display_name"] == "Provider A"


def test_discovery_never_accepts_preapproved_candidate(tmp_path):
    registry = ProviderCandidateRegistry(tmp_path / "providers.sqlite")
    approved = candidate(
        rights_status=RightsStatus.APPROVED,
        approved_by="directory",
        reviewed_at=NOW,
    )
    with pytest.raises(ValueError, match="pre-approved"):
        discover_and_record_provider_candidates(
            [SearchAdapter([approved])], registry,
            queries=("football data API",), discovered_at_utc=NOW,
        )
    assert registry.get_candidate("provider-a") is None


def test_discovery_requires_timezone_aware_intake_time(tmp_path):
    registry = ProviderCandidateRegistry(tmp_path / "providers.sqlite")
    with pytest.raises(ValueError, match="timezone-aware"):
        discover_and_record_provider_candidates(
            [SearchAdapter([candidate()])], registry,
            queries=("football data API",),
            discovered_at_utc=datetime(2026, 12, 18, 12),
        )
    assert registry.get_candidate("provider-a") is None


def test_approved_candidate_remains_idempotently_rediscoverable(tmp_path):
    registry = ProviderCandidateRegistry(tmp_path / "providers.sqlite")
    original = candidate(
        api_access_verified=True,
        commercial_use_rights_confirmed=True,
        retention_rights_confirmed=True,
        stable_record_ids=True,
        timezone_aware_kickoff=True,
    )
    registry.record_discovery(original, discovered_at_utc=NOW)
    registry.review(
        "provider-a", decision="approved", reviewer_id="reviewer-1",
        reason="rights and API access verified",
        evidence_references=("https://provider.example/terms",),
        reviewed_at_utc=NOW, valid_from_utc=NOW,
        valid_until_utc=datetime(2027, 1, 1, tzinfo=timezone.utc),
    )
    result = discover_and_record_provider_candidates(
        [SearchAdapter([original])], registry,
        queries=("football data API",), discovered_at_utc=NOW,
    )
    assert result.inserted_count == 0
    assert result.unchanged_count == 1
    assert registry.eligible_providers(purpose="live_capture", now_utc=NOW) == ()
    registry.record_evidence_check(
        "provider-a", evidence_kind="api_documentation",
        evidence_url="https://provider.example/docs", outcome="verified_unchanged",
        reviewer_id="reviewer-1", notes="Documentation manually checked.",
        checked_at_utc=NOW,
    )
    registry.record_evidence_check(
        "provider-a", evidence_kind="terms",
        evidence_url="https://provider.example/terms", outcome="verified_unchanged",
        reviewer_id="reviewer-1", notes="Terms manually checked.",
        checked_at_utc=NOW,
    )
    assert registry.eligible_providers(purpose="live_capture", now_utc=NOW) == ("provider-a",)


def test_batch_conflict_with_existing_identity_rolls_back_all_new_candidates(tmp_path):
    registry = ProviderCandidateRegistry(tmp_path / "providers.sqlite")
    registry.record_discovery(candidate("provider-z"), discovered_at_utc=NOW)
    changed_existing = candidate("provider-z", display_name="Changed existing claim")
    new_candidate = candidate("provider-a")

    with pytest.raises(ValueError, match="different evidence"):
        discover_and_record_provider_candidates(
            [SearchAdapter([new_candidate, changed_existing])], registry,
            queries=("football data API",), discovered_at_utc=NOW,
        )

    assert registry.get_candidate("provider-a") is None
    assert registry.get_candidate("provider-z")["display_name"] == "Provider A"


def test_registry_batch_rejects_duplicate_provider_identity(tmp_path):
    registry = ProviderCandidateRegistry(tmp_path / "providers.sqlite")
    repeated = candidate()
    with pytest.raises(ValueError, match="duplicate provider identity"):
        registry.record_discoveries((repeated, repeated), discovered_at_utc=NOW)
    assert registry.get_candidate("provider-a") is None


def test_discovery_records_append_only_source_sightings(tmp_path):
    registry = ProviderCandidateRegistry(tmp_path / "providers.sqlite")
    adapter = SearchAdapter([candidate()])
    discover_and_record_provider_candidates(
        [adapter], registry, queries=("football API", "results API"),
        discovered_at_utc=NOW,
    )

    history = registry.discovery_history("provider-a")
    assert len(history) == 2
    assert {item["adapter_id"] for item in history} == {"public-provider-directory"}
    assert {item["query"] for item in history} == {"football API", "results API"}
    assert len({item["candidate_fingerprint"] for item in history}) == 1
    assert all(item["observed_at_utc"] == NOW.isoformat() for item in history)


def test_repeated_discovery_appends_a_new_sighting_without_mutating_candidate(tmp_path):
    registry = ProviderCandidateRegistry(tmp_path / "providers.sqlite")
    first = candidate()
    discover_and_record_provider_candidates(
        [SearchAdapter([first])], registry, queries=("football API",),
        discovered_at_utc=NOW,
    )
    later = datetime(2026, 12, 19, 12, tzinfo=timezone.utc)
    discover_and_record_provider_candidates(
        [SearchAdapter([first])], registry, queries=("football API",),
        discovered_at_utc=later,
    )

    history = registry.discovery_history("provider-a")
    assert len(history) == 2
    assert history[0]["candidate_fingerprint"] == history[1]["candidate_fingerprint"]
    assert history[1]["observed_at_utc"] == later.isoformat()


def test_sighting_history_cannot_be_updated_or_deleted(tmp_path):
    import sqlite3

    registry = ProviderCandidateRegistry(tmp_path / "providers.sqlite")
    discover_and_record_provider_candidates(
        [SearchAdapter([candidate()])], registry, queries=("football API",),
        discovered_at_utc=NOW,
    )
    with sqlite3.connect(registry.path) as db:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            db.execute(
                "UPDATE provider_discovery_sightings SET query='changed' WHERE provider_id='provider-a'"
            )
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            db.execute(
                "DELETE FROM provider_discovery_sightings WHERE provider_id='provider-a'"
            )


def test_candidate_and_sighting_writes_roll_back_together(tmp_path):
    from types import SimpleNamespace
    import sqlite3

    registry = ProviderCandidateRegistry(tmp_path / "providers.sqlite")
    with pytest.raises(sqlite3.IntegrityError):
        registry.record_discoveries(
            (candidate(),),
            discovered_at_utc=NOW,
            observations=(SimpleNamespace(
                provider_id="missing-provider",
                adapter_id="directory-a",
                query="football API",
            ),),
            candidate_fingerprints={"missing-provider": "fingerprint"},
        )
    assert registry.get_candidate("provider-a") is None
    assert registry.discovery_history("missing-provider") == ()


def test_discovery_failure_is_persisted_without_exception_details(tmp_path):
    class FailingAdapter:
        adapter_id = "directory-timeout"

        def search_candidates(self, query):
            raise TimeoutError("authorization=secret-value")

    registry = ProviderCandidateRegistry(tmp_path / "providers.sqlite")
    result = discover_and_record_provider_candidates(
        [FailingAdapter()], registry, queries=("football API",),
        discovered_at_utc=NOW,
    )

    assert result.discovered_count == 0
    history = registry.discovery_failure_history()
    assert len(history) == 1
    assert history[0]["adapter_id"] == "directory-timeout"
    assert history[0]["error_code"] == "TimeoutError"
    assert history[0]["disposition"] == "retry"
    assert "secret-value" not in repr(history)


def test_discovery_failure_audit_is_append_only(tmp_path):
    import sqlite3

    class FailingAdapter:
        adapter_id = "directory-auth"

        def search_candidates(self, query):
            raise PermissionError("private credential")

    registry = ProviderCandidateRegistry(tmp_path / "providers.sqlite")
    discover_and_record_provider_candidates(
        [FailingAdapter()], registry, queries=("football API",),
        discovered_at_utc=NOW,
    )
    with sqlite3.connect(registry.path) as db:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            db.execute(
                "UPDATE provider_discovery_failures SET error_code='changed'"
            )
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            db.execute("DELETE FROM provider_discovery_failures")


def test_human_identity_review_is_append_only_and_does_not_merge_candidates(tmp_path):
    import sqlite3

    registry = ProviderCandidateRegistry(tmp_path / "providers.sqlite")
    registry.record_discoveries(
        (candidate("provider-a"), candidate("provider-b")),
        discovered_at_utc=NOW,
    )
    event_id = registry.review_identity_match(
        "provider-b", "provider-a", decision="same_entity",
        reviewer_id="reviewer-7",
        reason="Verified legal entity documents and API ownership.",
        evidence_references=("https://provider.example/legal-entity",),
        reviewed_at_utc=NOW,
    )
    history = registry.identity_review_history("provider-a", "provider-b")
    assert history[0]["event_id"] == event_id
    assert history[0]["left_provider_id"] == "provider-a"
    assert history[0]["right_provider_id"] == "provider-b"
    assert registry.get_candidate("provider-a") is not None
    assert registry.get_candidate("provider-b") is not None
    assert registry.eligible_providers(purpose="live_capture", now_utc=NOW) == ()

    with sqlite3.connect(registry.path) as db:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            db.execute(
                "UPDATE provider_identity_review_events SET decision='inconclusive'"
            )
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            db.execute("DELETE FROM provider_identity_review_events")


def test_identity_review_requires_both_registered_candidates_and_reviewer_evidence(tmp_path):
    registry = ProviderCandidateRegistry(tmp_path / "providers.sqlite")
    registry.record_discovery(candidate("provider-a"), discovered_at_utc=NOW)
    with pytest.raises(KeyError, match="both provider candidates"):
        registry.review_identity_match(
            "provider-a", "missing", decision="same_entity",
            reviewer_id="reviewer-7", reason="Evidence checked.",
            evidence_references=("https://provider.example/evidence",),
            reviewed_at_utc=NOW,
        )
    with pytest.raises(ValueError, match="evidence reference"):
        registry.review_identity_match(
            "provider-a", "provider-a", decision="same_entity",
            reviewer_id="reviewer-7", reason="Evidence checked.",
            evidence_references=(), reviewed_at_utc=NOW,
        )


def test_evidence_freshness_stale_changed_and_unavailable_block_eligibility(tmp_path):
    registry = ProviderCandidateRegistry(tmp_path / "providers.sqlite")
    approved = candidate(
        api_access_verified=True, commercial_use_rights_confirmed=True,
        retention_rights_confirmed=True, stable_record_ids=True,
        timezone_aware_kickoff=True,
    )
    registry.record_discovery(approved, discovered_at_utc=NOW)
    registry.review(
        "provider-a", decision="approved", reviewer_id="reviewer-1",
        reason="Rights and access checked.",
        evidence_references=("https://provider.example/terms",),
        reviewed_at_utc=NOW, valid_from_utc=NOW,
        valid_until_utc=datetime(2027, 1, 1, tzinfo=timezone.utc),
    )
    later = datetime(2026, 12, 19, 12, tzinfo=timezone.utc)
    for kind, url in (
        ("api_documentation", "https://provider.example/docs"),
        ("terms", "https://provider.example/terms"),
    ):
        registry.record_evidence_check(
            "provider-a", evidence_kind=kind, evidence_url=url,
            outcome="verified_unchanged", reviewer_id="reviewer-1",
            notes="Manually checked.", checked_at_utc=NOW,
        )
    assert registry.eligible_providers(purpose="live_capture", now_utc=later) == ("provider-a",)

    registry.record_evidence_check(
        "provider-a", evidence_kind="terms",
        evidence_url="https://provider.example/terms", outcome="changed",
        reviewer_id="reviewer-1", notes="Terms page changed; re-review required.",
        checked_at_utc=later,
    )
    assert registry.eligible_providers(purpose="live_capture", now_utc=later) == ()
    assert registry.get_candidate("provider-a")["current_decision"] == "approved_evidence_not_fresh"


def test_evidence_check_rejects_wrong_url_future_date_and_invalid_outcome(tmp_path):
    registry = ProviderCandidateRegistry(tmp_path / "providers.sqlite")
    registry.record_discovery(candidate(), discovered_at_utc=NOW)
    with pytest.raises(ValueError, match="registered candidate reference"):
        registry.record_evidence_check(
            "provider-a", evidence_kind="terms",
            evidence_url="https://other.example/terms", outcome="verified_unchanged",
            reviewer_id="reviewer", notes="checked", checked_at_utc=NOW,
        )
    registry.record_evidence_check(
        "provider-a", evidence_kind="terms",
        evidence_url="https://provider.example/terms", outcome="verified_unchanged",
        reviewer_id="reviewer", notes="checked",
        checked_at_utc=datetime(2026, 12, 20, tzinfo=timezone.utc),
    )
    freshness = registry.evidence_freshness("provider-a", now_utc=NOW)
    assert freshness["terms"]["status"] == "invalid_future_timestamp"
    assert freshness["eligible"] is False


def test_evidence_check_history_is_append_only(tmp_path):
    import sqlite3
    registry = ProviderCandidateRegistry(tmp_path / "providers.sqlite")
    registry.record_discovery(candidate(), discovered_at_utc=NOW)
    registry.record_evidence_check(
        "provider-a", evidence_kind="terms",
        evidence_url="https://provider.example/terms", outcome="unavailable",
        reviewer_id="reviewer", notes="Could not access terms.", checked_at_utc=NOW,
    )
    with sqlite3.connect(registry.path) as db:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            db.execute("UPDATE provider_evidence_checks SET outcome='verified_unchanged'")
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            db.execute("DELETE FROM provider_evidence_checks")
