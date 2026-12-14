from datetime import datetime, timezone

import pytest

from omegaplus_engine.strategy.hypothesis_registry import ResearchHypothesisRegistry
from omegaplus_engine.strategy.research_approval_service import (
    AuthenticatedResearchPrincipal,
    ResearchApprovalService,
)

NOW = datetime(2026, 12, 14, tzinfo=timezone.utc)


def make_proposal():
    import hashlib
    import json

    identity = {
        "market_id": "over_2_5",
        "candidate_id": "candidate-auth-test",
        "benchmark_id": "baseline-v1",
        "evidence_fingerprint": "sha256:" + "a" * 64,
    }
    fingerprint = hashlib.sha256(
        json.dumps(identity, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return {
        "hypothesis_id": "hypothesis_" + fingerprint[:24],
        "hypothesis_fingerprint": fingerprint,
        **identity,
        "status": "awaiting_research_review",
        "candidate_modified": False,
        "experiment_created": False,
        "promotion_eligible": False,
        "deployment_authorized": False,
    }


def test_service_derives_audit_actor_from_authenticated_principal(tmp_path):
    registry = ResearchHypothesisRegistry(tmp_path / "registry.sqlite")
    hypothesis_id = registry.enqueue(make_proposal(), created_at_utc=NOW)
    principals = {
        "valid-review-session": AuthenticatedResearchPrincipal(
            "reviewer:42", frozenset({"research_approval:review"})
        )
    }
    service = ResearchApprovalService(registry, principals.get)

    event_id = service.approve_or_reject(
        "valid-review-session",
        hypothesis_id,
        "approved_for_validation",
        note="Independent review completed.",
        occurred_at_utc=NOW,
    )

    event = registry.get(hypothesis_id)["events"][-1]
    assert event["event_id"] == event_id
    assert event["actor"] == "reviewer:42"
    registry.close()


def test_trusted_approval_service_persists_explicit_expiry_policy(tmp_path):
    registry = ResearchHypothesisRegistry(tmp_path / "registry.sqlite")
    hypothesis_id = registry.enqueue(make_proposal(), created_at_utc=NOW)
    principal = AuthenticatedResearchPrincipal(
        "reviewer:42", frozenset({"research_approval:review"})
    )
    service = ResearchApprovalService(registry, lambda _credential: principal)
    expires_at = NOW.replace(hour=1)

    approval_id = service.approve_or_reject(
        "session",
        hypothesis_id,
        "approved_for_validation",
        note="Approved for a bounded validation window.",
        occurred_at_utc=NOW,
        expires_at_utc=expires_at,
    )

    policy = registry.get_approval_expiry_policy(approval_id)
    assert policy["policy_type"] == "expires_at"
    assert policy["expires_at_utc"] == "2026-12-14T01:00:00Z"
    assert policy["legacy"] is False
    registry.close()


def test_unrecognized_credential_cannot_write_review(tmp_path):
    registry = ResearchHypothesisRegistry(tmp_path / "registry.sqlite")
    hypothesis_id = registry.enqueue(make_proposal(), created_at_utc=NOW)
    service = ResearchApprovalService(registry, lambda _credential: None)

    with pytest.raises(PermissionError, match="authenticated"):
        service.approve_or_reject(
            "forged-session", hypothesis_id, "approved_for_validation",
            note="Forged request.", occurred_at_utc=NOW,
        )

    assert registry.get(hypothesis_id)["current_status"] == "awaiting_research_review"
    registry.close()


def test_review_permission_does_not_imply_revocation_permission(tmp_path):
    registry = ResearchHypothesisRegistry(tmp_path / "registry.sqlite")
    hypothesis_id = registry.enqueue(make_proposal(), created_at_utc=NOW)
    principal = AuthenticatedResearchPrincipal(
        "reviewer:42", frozenset({"research_approval:review"})
    )
    service = ResearchApprovalService(registry, lambda _credential: principal)
    service.approve_or_reject(
        "session", hypothesis_id, "approved_for_validation",
        note="Approved.", occurred_at_utc=NOW,
    )

    with pytest.raises(PermissionError, match="research_approval:revoke"):
        service.revoke(
            "session", hypothesis_id, note="Not authorized.",
            occurred_at_utc=NOW.replace(second=1),
        )

    assert registry.get(hypothesis_id)["current_status"] == "approved_for_validation"
    registry.close()


def test_revocation_uses_resolved_principal_not_caller_actor_text(tmp_path):
    registry = ResearchHypothesisRegistry(tmp_path / "registry.sqlite")
    hypothesis_id = registry.enqueue(make_proposal(), created_at_utc=NOW)
    principal = AuthenticatedResearchPrincipal(
        "reviewer:77", frozenset({
            "research_approval:review", "research_approval:revoke"
        })
    )
    service = ResearchApprovalService(registry, lambda _credential: principal)
    service.approve_or_reject(
        "session", hypothesis_id, "approved_for_validation",
        note="Approved.", occurred_at_utc=NOW,
    )
    service.revoke(
        "session", hypothesis_id, note="Approval withdrawn.",
        occurred_at_utc=NOW.replace(second=1),
    )

    events = registry.get(hypothesis_id)["events"]
    assert events[-1]["actor"] == "reviewer:77"
    assert events[-1]["status"] == "approval_revoked"
    registry.close()


def test_system_principal_is_rejected_even_with_permissions(tmp_path):
    registry = ResearchHypothesisRegistry(tmp_path / "registry.sqlite")
    hypothesis_id = registry.enqueue(make_proposal(), created_at_utc=NOW)
    principal = AuthenticatedResearchPrincipal(
        "system", frozenset({"research_approval:review"})
    )
    service = ResearchApprovalService(registry, lambda _credential: principal)

    with pytest.raises(PermissionError, match="system"):
        service.approve_or_reject(
            "session", hypothesis_id, "approved_for_validation",
            note="Must be rejected.", occurred_at_utc=NOW,
        )
    registry.close()


def test_malformed_permission_claims_fail_closed(tmp_path):
    registry = ResearchHypothesisRegistry(tmp_path / "registry.sqlite")
    hypothesis_id = registry.enqueue(make_proposal(), created_at_utc=NOW)
    principal = AuthenticatedResearchPrincipal(
        "reviewer:42", ["research_approval:review"]
    )
    service = ResearchApprovalService(registry, lambda _credential: principal)

    with pytest.raises(PermissionError, match="permissions are malformed"):
        service.approve_or_reject(
            "session", hypothesis_id, "approved_for_validation",
            note="Malformed claims must fail.", occurred_at_utc=NOW,
        )
    assert registry.get(hypothesis_id)["current_status"] == "awaiting_research_review"
    registry.close()


def research_result(hypothesis_id):
    return {
        "hypothesis_id": hypothesis_id,
        "research_only": True,
        "candidate_modified": False,
        "experiment_created": False,
        "promotion_eligible": False,
        "deployment_authorized": False,
        "production_model_changed": False,
        "evaluation_status": "completed",
    }


def test_service_revocation_committed_first_blocks_atomic_result_acceptance(tmp_path):
    from omegaplus_engine.strategy.hypothesis_registry import ApprovalAuthorizationError

    registry = ResearchHypothesisRegistry(tmp_path / "registry.sqlite")
    hypothesis_id = registry.enqueue(make_proposal(), created_at_utc=NOW)
    principal = AuthenticatedResearchPrincipal(
        "reviewer:77",
        frozenset({"research_approval:review", "research_approval:revoke"}),
    )
    service = ResearchApprovalService(registry, lambda _credential: principal)
    approval_id = service.approve_or_reject(
        "session", hypothesis_id, "approved_for_validation",
        note="Approved.", occurred_at_utc=NOW,
    )
    service.revoke(
        "session", hypothesis_id, note="Withdrawn before acceptance.",
        occurred_at_utc=NOW.replace(second=1),
    )

    with pytest.raises(ApprovalAuthorizationError, match="no longer current"):
        registry.accept_result(hypothesis_id, approval_id, research_result(hypothesis_id))

    assert registry.get_accepted_result(hypothesis_id, approval_id) is None
    registry.close()


def test_atomic_result_accepted_before_service_revocation_remains_canonical(tmp_path):
    registry = ResearchHypothesisRegistry(tmp_path / "registry.sqlite")
    hypothesis_id = registry.enqueue(make_proposal(), created_at_utc=NOW)
    principal = AuthenticatedResearchPrincipal(
        "reviewer:77",
        frozenset({"research_approval:review", "research_approval:revoke"}),
    )
    service = ResearchApprovalService(registry, lambda _credential: principal)
    approval_id = service.approve_or_reject(
        "session", hypothesis_id, "approved_for_validation",
        note="Approved.", occurred_at_utc=NOW,
    )
    result = research_result(hypothesis_id)

    accepted = registry.accept_result(hypothesis_id, approval_id, result)
    service.revoke(
        "session", hypothesis_id, note="Withdrawn after acceptance.",
        occurred_at_utc=NOW.replace(hour=1),
    )
    replay = registry.accept_result(hypothesis_id, approval_id, result)

    assert accepted["result_id"] == replay["result_id"]
    assert replay["result"] == result
    assert registry.get_accepted_result(hypothesis_id, approval_id)["result"] == result
    registry.close()
