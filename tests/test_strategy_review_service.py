from datetime import datetime, timezone
import hashlib
import json

import pytest

from omegaplus_engine.strategy.hypothesis_registry import ResearchHypothesisRegistry
from omegaplus_engine.strategy.review_service import (
    AuthenticatedReviewer,
    HypothesisReviewService,
    ReviewerAuthenticationError,
    ReviewerAuthorizationError,
)


NOW = datetime(2026, 12, 14, tzinfo=timezone.utc)


def make_proposal():
    identity = {
        "market_id": "over_2_5",
        "candidate_id": "candidate-review-service",
        "benchmark_id": "baseline-v1",
        "evidence_fingerprint": "sha256:" + "9" * 64,
    }
    fingerprint = hashlib.sha256(
        json.dumps(identity, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return {
        "hypothesis_id": "hypothesis_" + fingerprint[:24],
        "hypothesis_fingerprint": fingerprint,
        **identity,
        "source_screening_cycle_id": "screening_review_service",
        "screening_as_of_utc": "2026-12-01T00:00:00Z",
        "settled_samples": 150,
        "question": "Verify authenticated review actor provenance.",
        "required_next_step": "independent_hypothesis_review_and_prospective_validation",
        "status": "awaiting_research_review",
        "candidate_modified": False,
        "experiment_created": False,
        "promotion_eligible": False,
        "deployment_authorized": False,
    }


def test_review_actor_is_derived_from_authenticated_principal(tmp_path):
    registry = ResearchHypothesisRegistry(tmp_path / "hypotheses.sqlite")
    hypothesis_id = registry.enqueue(make_proposal(), created_at_utc=NOW)
    service = HypothesisReviewService(
        registry,
        lambda credential: AuthenticatedReviewer(
            subject="oidc|reviewer-42",
            permissions=frozenset({"hypotheses:review"}),
        ) if credential == "valid-token" else None,
    )

    event_id = service.record_review(
        "valid-token",
        hypothesis_id,
        "approved_for_validation",
        note="Frozen protocol independently reviewed.",
        occurred_at_utc=NOW,
    )

    record = registry.get(hypothesis_id)
    assert record["events"][-1]["event_id"] == event_id
    assert record["events"][-1]["actor"] == "oidc|reviewer-42"
    registry.close()


def test_review_service_rejects_missing_invalid_and_unverified_credentials(tmp_path):
    registry = ResearchHypothesisRegistry(tmp_path / "hypotheses.sqlite")
    hypothesis_id = registry.enqueue(make_proposal(), created_at_utc=NOW)
    service = HypothesisReviewService(registry, lambda _credential: None)

    with pytest.raises(ReviewerAuthenticationError, match="non-empty"):
        service.record_review("", hypothesis_id, "approved_for_validation", note="Review")
    with pytest.raises(ReviewerAuthenticationError, match="no verified reviewer principal"):
        service.record_review("bad-token", hypothesis_id, "approved_for_validation", note="Review")
    registry.close()


def test_review_service_enforces_distinct_review_and_revoke_permissions(tmp_path):
    registry = ResearchHypothesisRegistry(tmp_path / "hypotheses.sqlite")
    hypothesis_id = registry.enqueue(make_proposal(), created_at_utc=NOW)
    principals = {
        "review-token": AuthenticatedReviewer(
            subject="reviewer-1", permissions=frozenset({"hypotheses:review"})
        ),
        "revoke-token": AuthenticatedReviewer(
            subject="reviewer-2", permissions=frozenset({"hypotheses:revoke"})
        ),
    }
    service = HypothesisReviewService(registry, principals.__getitem__)

    service.record_review(
        "review-token", hypothesis_id, "approved_for_validation",
        note="Approved.", occurred_at_utc=NOW,
    )
    with pytest.raises(ReviewerAuthorizationError, match="hypotheses:revoke"):
        service.revoke_approval(
            "review-token", hypothesis_id, note="Not authorized.", occurred_at_utc=NOW
        )

    event_id = service.revoke_approval(
        "revoke-token", hypothesis_id,
        note="Approval withdrawn by authorized reviewer.",
        occurred_at_utc=NOW.replace(second=1),
    )
    record = registry.get(hypothesis_id)
    assert record["events"][-1]["event_id"] == event_id
    assert record["events"][-1]["actor"] == "reviewer-2"
    assert record["current_status"] == "approval_revoked"
    registry.close()


def test_request_cannot_override_audit_actor(tmp_path):
    registry = ResearchHypothesisRegistry(tmp_path / "hypotheses.sqlite")
    hypothesis_id = registry.enqueue(make_proposal(), created_at_utc=NOW)
    service = HypothesisReviewService(
        registry,
        lambda _credential: AuthenticatedReviewer(
            subject="verified-subject",
            permissions=frozenset({"hypotheses:review"}),
        ),
    )

    with pytest.raises(TypeError):
        service.record_review(
            "valid-token",
            hypothesis_id,
            "approved_for_validation",
            actor="forged-request-actor",
            note="Attempt to override actor.",
            occurred_at_utc=NOW,
        )
    registry.close()


def test_service_rejects_authenticator_without_trusted_callable(tmp_path):
    registry = ResearchHypothesisRegistry(tmp_path / "hypotheses.sqlite")
    with pytest.raises(ValueError, match="trusted callable"):
        HypothesisReviewService(registry, None)
    registry.close()
