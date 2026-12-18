from datetime import datetime, timezone

import pytest

from omegaplus_engine.strategy.artifact_registry import SQLiteArtifactRegistry
from omegaplus_engine.strategy.controlled_deployment import ControlledDeploymentAdapter
from omegaplus_engine.strategy.deployment_release_gate import GatePolicy, ReleaseEvidence


NOW = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)
KEY = b"z" * 32


class FakeTarget:
    def __init__(self, *, fail=False, fail_before_apply=False):
        self.calls = []
        self.fail = fail
        self.fail_before_apply = fail_before_apply
        self.current = {}

    def apply_release(self, **kwargs):
        self.calls.append(kwargs)
        if self.fail_before_apply:
            raise TimeoutError("request rejected before application")
        self.current[kwargs["market_id"]] = {
            "market_id": kwargs["market_id"],
            "release_id": kwargs["release_id"],
            "artifact_digest": kwargs["artifact_digest"],
            "observed_at": datetime.now(timezone.utc).isoformat(),
            "authenticated": True,
            "consistency": "strong",
            "revision": "fake-provider-revision",
        }
        if self.fail:
            raise TimeoutError("target response lost")
        return {"success": True, "provider_release": kwargs["release_id"]}

    def read_release(self, *, market_id):
        return self.current.get(market_id, {
            "market_id": market_id, "release_id": None, "artifact_digest": None,
            "observed_at": datetime.now(timezone.utc).isoformat(), "authenticated": True,
            "consistency": "strong", "revision": "fake-provider-revision",
        })


class FakeReadbackVerifier:
    """Test double only; it is not cryptographic authentication."""

    def __init__(self, *, accept=True):
        self.accept = accept
        self.calls = []

    def verify(self, readback, *, expected_market_id):
        self.calls.append(expected_market_id)
        return self.accept and readback.get("authenticated") is True and (
            readback.get("market_id") == expected_market_id
        )


class RaisingReadbackVerifier:
    def verify(self, readback, *, expected_market_id):
        raise RuntimeError("trust store unavailable")


def setup(*, enabled=True, target=None, database=":memory:", verifier=True):
    registry = SQLiteArtifactRegistry()
    manifest = registry.register(
        b"model-binary-v1", market_id="over_2_5", model_version="2.0",
        dataset_lineage=("dataset:2026-11",),
        evaluation_policy_version="policy:over25-v2",
        evidence_refs=("holdout:release-22", "shadow:release-22"),
        signer_key_id="signer-1", signing_key=KEY, created_at=NOW,
    )
    policy = GatePolicy(required_evidence=("holdout", "shadow", "data_rights"))
    adapter = ControlledDeploymentAdapter(
        registry=registry, gate_policy=policy, verification_keys={"signer-1": KEY},
        target=target, enabled=enabled, database=database,
        readback_verifier=(FakeReadbackVerifier() if verifier is True else (None if verifier is False else verifier)),
    )
    candidate = ReleaseEvidence(
        artifact_digest=manifest.artifact_digest, market_id="over_2_5",
        generated_at=NOW,
        evidence={"holdout": True, "shadow": True, "data_rights": True},
        holdout_samples=1000, brier_score=0.17, calibration_error=0.02,
        live_error_rate=0.01,
    )
    return adapter, candidate, manifest


def test_adapter_has_no_public_unsigned_deployment_entrypoint():
    adapter, _, _ = setup()
    assert not hasattr(adapter, "deploy")
    assert callable(getattr(adapter, "_deploy_verified_evidence", None))


def test_deployment_is_disabled_by_default_and_never_calls_target():
    target = FakeTarget()
    adapter, candidate, _ = setup(enabled=False, target=target)
    result = adapter._deploy_verified_evidence(
        authorization_id="test-authorization",
        policy_evidence=candidate, release_id="release-2",
        expected_current_release_id=None, idempotency_key="deploy-2", now=NOW,
    )
    assert result["decision"] == "blocked"
    assert result["reason"] == "deployment_adapter_disabled_or_target_missing"
    assert target.calls == []


def test_release_gates_block_activation_before_target_call():
    target = FakeTarget()
    adapter, candidate, _ = setup(target=target)
    candidate = ReleaseEvidence(
        artifact_digest=candidate.artifact_digest, market_id=candidate.market_id,
        generated_at=NOW, evidence={"holdout": True, "shadow": False, "data_rights": True},
        holdout_samples=1000, brier_score=0.17, calibration_error=0.02,
    )
    result = adapter._deploy_verified_evidence(
        authorization_id="test-authorization",
        policy_evidence=candidate, release_id="release-2",
        expected_current_release_id=None, idempotency_key="deploy-2", now=NOW,
    )
    assert result["reason"] == "release_gates_failed"
    assert target.calls == []


def test_verified_release_is_activated_and_market_state_advances():
    target = FakeTarget()
    adapter, candidate, _ = setup(target=target)
    result = adapter._deploy_verified_evidence(
        authorization_id="test-authorization",
        policy_evidence=candidate, release_id="release-2",
        expected_current_release_id=None, idempotency_key="deploy-2", now=NOW,
    )
    assert result["decision"] == "applied"
    assert target.calls[0]["artifact"] == b"model-binary-v1"
    assert adapter.current_release("over_2_5")["current_release_id"] == "release-2"


def test_idempotent_replay_does_not_call_target_twice():
    target = FakeTarget()
    adapter, candidate, _ = setup(target=target)
    args = {
        "authorization_id": "test-authorization",
        "policy_evidence": candidate, "release_id": "release-2",
        "expected_current_release_id": None, "idempotency_key": "deploy-2", "now": NOW,
    }
    assert adapter._deploy_verified_evidence(**args)["decision"] == "applied"
    assert adapter._deploy_verified_evidence(**args)["decision"] == "already_applied"
    assert len(target.calls) == 1


def test_idempotency_key_cannot_be_reused_for_different_release():
    target = FakeTarget()
    adapter, candidate, _ = setup(target=target)
    adapter._deploy_verified_evidence(
        authorization_id="test-authorization",
        policy_evidence=candidate, release_id="release-2",
        expected_current_release_id=None, idempotency_key="same-key", now=NOW,
    )
    with pytest.raises(ValueError, match="already bound"):
        adapter._deploy_verified_evidence(
        authorization_id="test-authorization",
            policy_evidence=candidate, release_id="release-3",
            expected_current_release_id="release-2",
            expected_current_digest=candidate.artifact_digest,
            idempotency_key="same-key", now=NOW,
        )



def test_idempotency_key_is_bound_to_expected_prior_artifact_digest():
    target = FakeTarget()
    adapter, candidate, _ = setup(target=target)
    args = {
        "authorization_id": "test-authorization",
        "policy_evidence": candidate, "release_id": "release-2",
        "expected_current_release_id": None, "expected_current_digest": None,
        "idempotency_key": "stable-key", "now": NOW,
    }
    assert adapter._deploy_verified_evidence(**args)["decision"] == "applied"
    changed = dict(args)
    changed["expected_current_release_id"] = "release-2"
    changed["expected_current_digest"] = "0" * 64
    with pytest.raises(ValueError, match="already bound"):
        adapter._deploy_verified_evidence(**changed)
    assert len(target.calls) == 1

def test_compare_and_swap_rejects_stale_expected_current_release():
    target = FakeTarget()
    adapter, candidate, _ = setup(target=target)
    with pytest.raises(RuntimeError, match="compare-and-swap"):
        adapter._deploy_verified_evidence(
        authorization_id="test-authorization",
            policy_evidence=candidate, release_id="release-2",
            expected_current_release_id="release-old",
            expected_current_digest=candidate.artifact_digest,
            idempotency_key="deploy-2", now=NOW,
        )
    assert target.calls == []


def test_ambiguous_target_failure_is_not_silently_retried():
    target = FakeTarget(fail=True)
    adapter, candidate, _ = setup(target=target)
    args = {
        "authorization_id": "test-authorization",
        "policy_evidence": candidate, "release_id": "release-2",
        "expected_current_release_id": None, "idempotency_key": "deploy-2", "now": NOW,
    }
    first = adapter._deploy_verified_evidence(**args)
    second = adapter._deploy_verified_evidence(**args)
    assert first["decision"] == "outcome_unknown_requires_reconciliation"
    assert second["decision"] == "blocked"
    assert second["status"] == "outcome_unknown"
    assert len(target.calls) == 1


def test_rollback_requires_authorization_and_verified_market_artifact():
    target = FakeTarget()
    adapter, candidate, manifest = setup(target=target)
    assert adapter.rollback(
        target_digest=manifest.artifact_digest, market_id="over_2_5",
        release_id="release-previous", expected_current_release_id="release-current",
        idempotency_key="rollback-1", authorized=False,
    )["reason"] == "rollback_authorization_missing"
    result = adapter.rollback(
        target_digest=manifest.artifact_digest, market_id="draw",
        release_id="release-previous", expected_current_release_id="release-current",
        idempotency_key="rollback-2", authorized=True,
    )
    assert result["decision"] == "blocked"
    assert target.calls == []



def test_ambiguous_deployment_is_reconciled_from_provider_readback_without_retry():
    target = FakeTarget(fail=True)
    adapter, candidate, _ = setup(target=target)
    result = adapter._deploy_verified_evidence(
        authorization_id="test-authorization",
        policy_evidence=candidate, release_id="release-2",
        expected_current_release_id=None, idempotency_key="deploy-ambiguous", now=NOW,
    )
    assert result["decision"] == "outcome_unknown_requires_reconciliation"
    reconciled = adapter.reconcile("deploy-ambiguous")
    assert reconciled == {"decision": "reconciled_applied", "release_id": "release-2"}
    assert adapter.current_release("over_2_5")["current_release_id"] == "release-2"
    assert len(target.calls) == 1
    assert adapter.reconcile("deploy-ambiguous") == {
        "decision": "already_reconciled", "status": "succeeded"
    }


def test_reconciliation_records_not_applied_and_does_not_advance_state():
    target = FakeTarget(fail_before_apply=True)
    adapter, candidate, _ = setup(target=target)
    result = adapter._deploy_verified_evidence(
        authorization_id="test-authorization",
        policy_evidence=candidate, release_id="release-2",
        expected_current_release_id=None, idempotency_key="deploy-not-applied", now=NOW,
    )
    assert result["decision"] == "outcome_unknown_requires_reconciliation"
    reconciled = adapter.reconcile("deploy-not-applied")
    assert reconciled["decision"] == "reconciled_not_applied"
    assert adapter.current_release("over_2_5") is None
    assert len(target.calls) == 1


def test_reconciliation_survives_adapter_restart(tmp_path):
    database = str(tmp_path / "deployment.sqlite")
    target = FakeTarget(fail=True)
    adapter, candidate, _ = setup(target=target, database=database)
    adapter._deploy_verified_evidence(
        authorization_id="test-authorization",
        policy_evidence=candidate, release_id="release-2",
        expected_current_release_id=None, idempotency_key="deploy-restart", now=NOW,
    )
    adapter.close()
    reopened = ControlledDeploymentAdapter(
        registry=adapter.registry, gate_policy=adapter.gate_policy,
        verification_keys={"signer-1": KEY}, database=database,
        target=target, enabled=True, readback_verifier=FakeReadbackVerifier(),
    )
    assert reopened.reconcile("deploy-restart")["decision"] == "reconciled_applied"
    assert reopened.current_release("over_2_5")["current_release_id"] == "release-2"
    assert len(target.calls) == 1


def test_reconciliation_rejects_prior_release_id_with_wrong_digest():
    target = FakeTarget()
    adapter, candidate, _ = setup(target=target)
    adapter._deploy_verified_evidence(
        authorization_id="test-authorization",
        policy_evidence=candidate, release_id="release-current",
        expected_current_release_id=None, idempotency_key="deploy-base", now=NOW,
    )
    target.fail_before_apply = True
    ambiguous = adapter._deploy_verified_evidence(
        authorization_id="test-authorization",
        policy_evidence=candidate, release_id="release-next",
        expected_current_release_id="release-current",
        expected_current_digest=candidate.artifact_digest,
        idempotency_key="deploy-next", now=NOW,
    )
    assert ambiguous["decision"] == "outcome_unknown_requires_reconciliation"
    target.current["over_2_5"]["artifact_digest"] = "f" * 64
    result = adapter.reconcile("deploy-next")
    assert result == {"decision": "unresolved", "reason": "state_mismatch"}
    assert adapter.current_release("over_2_5")["current_release_id"] == "release-current"

def test_verified_rollback_uses_compare_and_swap_and_target_confirmation():
    target = FakeTarget()
    adapter, candidate, manifest = setup(target=target)
    deployed = adapter._deploy_verified_evidence(
        authorization_id="test-authorization",
        policy_evidence=candidate, release_id="release-current",
        expected_current_release_id=None, idempotency_key="deploy-current", now=NOW,
    )
    assert deployed["decision"] == "applied"
    result = adapter.rollback(
        target_digest=manifest.artifact_digest, market_id="over_2_5",
        release_id="release-previous", expected_current_release_id="release-current",
        expected_current_digest=manifest.artifact_digest,
        idempotency_key="rollback-1", authorized=True,
    )
    assert result["decision"] == "applied"
    assert target.calls[1]["operation"] == "rollback"
    assert adapter.current_release("over_2_5")["current_release_id"] == "release-previous"



def test_reconciliation_fails_closed_when_no_trusted_readback_verifier_is_configured():
    target = FakeTarget(fail=True)
    adapter, candidate, _ = setup(target=target, verifier=False)
    result = adapter._deploy_verified_evidence(
        authorization_id="test-authorization",
        policy_evidence=candidate, release_id="release-untrusted",
        expected_current_release_id=None, idempotency_key="untrusted-no-verifier", now=NOW,
    )
    assert result["decision"] == "outcome_unknown_requires_reconciliation"
    reconciled = adapter.reconcile("untrusted-no-verifier")
    assert reconciled == {
        "decision": "unresolved", "reason": "provider_readback_verifier_unconfigured"
    }
    assert adapter.current_release("over_2_5") is None


def test_reconciliation_rejects_readback_when_trust_verifier_returns_false():
    target = FakeTarget(fail=True)
    adapter, candidate, _ = setup(
        target=target, verifier=FakeReadbackVerifier(accept=False)
    )
    adapter._deploy_verified_evidence(
        authorization_id="test-authorization",
        policy_evidence=candidate, release_id="release-untrusted",
        expected_current_release_id=None, idempotency_key="untrusted-false", now=NOW,
    )
    reconciled = adapter.reconcile("untrusted-false")
    assert reconciled == {
        "decision": "unresolved", "reason": "provider_readback_authentication_failed"
    }
    assert adapter.current_release("over_2_5") is None


def test_reconciliation_fails_closed_when_trust_verifier_raises():
    target = FakeTarget(fail=True)
    adapter, candidate, _ = setup(target=target, verifier=RaisingReadbackVerifier())
    adapter._deploy_verified_evidence(
        authorization_id="test-authorization",
        policy_evidence=candidate, release_id="release-untrusted",
        expected_current_release_id=None, idempotency_key="untrusted-error", now=NOW,
    )
    reconciled = adapter.reconcile("untrusted-error")
    assert reconciled == {
        "decision": "unresolved", "reason": "provider_readback_verification_failed"
    }
    assert adapter.current_release("over_2_5") is None


def test_controlled_reconciliation_uses_real_ed25519_readback_verifier():
    import base64
    import json
    from dataclasses import replace
    from datetime import timedelta
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from omegaplus_engine.strategy.provider_replay_protection import ReplayProtectionStore
    from omegaplus_engine.strategy.provider_response_signature import (
        Ed25519ProviderResponseAuthenticator, TrustedProviderKey)
    from omegaplus_engine.strategy.provider_response_trust import ProviderResponseEnvelope
    from omegaplus_engine.strategy.provider_signed_readback import Ed25519ProviderReadbackVerifier

    private = Ed25519PrivateKey.generate()
    public = private.public_key().public_bytes(
        encoding=serialization.Encoding.Raw, format=serialization.PublicFormat.Raw)
    expected_request, expected_nonce = "readback-request", "readback-nonce"

    class SignedTarget(FakeTarget):
        def read_release(self, *, market_id):
            claims = dict(self.current[market_id])
            claims["authenticated"] = True
            claims["consistency"] = "strong"
            claims["revision"] = "signed-provider-revision"
            body = json.dumps(claims, sort_keys=True, separators=(",", ":")).encode("ascii")
            issued = datetime.now(timezone.utc) - timedelta(seconds=1)
            expires = datetime.now(timezone.utc) + timedelta(seconds=45)
            unsigned = ProviderResponseEnvelope(
                body, b"pending", "provider-key", expected_request, expected_nonce,
                market_id, "provider-a", issued, expires)
            signed = replace(unsigned, signature=private.sign(
                __import__(
                    "omegaplus_engine.strategy.provider_response_signature",
                    fromlist=["canonical_provider_response"]
                ).canonical_provider_response(unsigned)))
            claims["signed_envelope"] = {
                "response_body_b64": base64.b64encode(body).decode("ascii"),
                "signature_b64": base64.b64encode(signed.signature).decode("ascii"),
                "key_id": signed.key_id, "request_id": signed.request_id,
                "nonce": signed.nonce, "market_id": signed.market_id,
                "provider_id": signed.provider_id,
                "issued_at": issued.isoformat(), "expires_at": expires.isoformat(),
            }
            return claims

    target = SignedTarget(fail=True)
    verifier = Ed25519ProviderReadbackVerifier(
        authenticator=Ed25519ProviderResponseAuthenticator([
            TrustedProviderKey("provider-key", "provider-a", public)]),
        replay_store=ReplayProtectionStore(), provider_id="provider-a",
        challenge_lookup=lambda market, request_id: (expected_request, expected_nonce))
    adapter, candidate, _ = setup(target=target, verifier=verifier)
    result = adapter._deploy_verified_evidence(
        authorization_id="test-authorization",
        policy_evidence=candidate, release_id="release-2",
        expected_current_release_id=None, idempotency_key="signed-reconcile", now=NOW)
    assert result["decision"] == "outcome_unknown_requires_reconciliation"
    reconciled = adapter.reconcile("signed-reconcile")
    assert reconciled["decision"] == "reconciled_applied"
    assert adapter.current_release("over_2_5")["current_release_id"] == "release-2"
    assert len(target.calls) == 1
