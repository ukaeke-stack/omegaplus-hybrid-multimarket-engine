from datetime import datetime, timezone

import pytest

from omegaplus_engine.strategy.signed_evidence_deployment import SignedEvidenceDeploymentGate


NOW = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)


class FakeAdapter:
    def __init__(self):
        self.calls = []

    def _deploy_verified_evidence(self, **kwargs):
        self.calls.append(kwargs)
        return {"decision": "blocked", "reason": "adapter_disabled"}


class FakeManagedVerifier:
    def __init__(self, *, error=None):
        self.error = error
        self.calls = []

    def verify(self, envelope, **kwargs):
        self.calls.append((envelope, kwargs))
        if self.error:
            raise ValueError(self.error)
        return "verified-release-evidence"


class FakeAuthorizationVerifier:
    def __init__(self, *, error=None):
        self.error = error
        self.calls = []

    def verify_and_consume(self, envelope, **kwargs):
        self.calls.append((envelope, kwargs))
        if self.error:
            raise ValueError(self.error)
        return {"authorization_id": "auth-1", "market_id": kwargs["expected_market_id"],
                "artifact_digest": kwargs["expected_artifact_digest"],
                "release_id": kwargs["expected_release_id"]}


def test_signed_gate_requires_two_independent_signed_statements_before_deployment():
    adapter, evidence, authorization = FakeAdapter(), FakeManagedVerifier(), FakeAuthorizationVerifier()
    gate = SignedEvidenceDeploymentGate(
        adapter=adapter, evidence_verifier=evidence,
        deployment_authorization_verifier=authorization)
    result = gate.deploy(
        signed_evidence=b"signed-evidence",
        deployment_authorization=b"signed-authorization",
        market_id="over_2_5", artifact_digest="a" * 64, release_id="release-1",
        expected_current_release_id=None, idempotency_key="signed-1", now=NOW)
    assert result["reason"] == "adapter_disabled"
    assert evidence.calls[0][1]["expected_market_id"] == "over_2_5"
    assert evidence.calls[0][1]["expected_artifact_digest"] == "a" * 64
    assert authorization.calls[0][1]["expected_release_id"] == "release-1"
    assert adapter.calls[0]["authorization_id"] == "auth-1"


def test_missing_authorization_or_verifier_never_reaches_deployment():
    adapter, evidence = FakeAdapter(), FakeManagedVerifier()
    gate = SignedEvidenceDeploymentGate(adapter=adapter, evidence_verifier=evidence)
    result = gate.deploy(
        signed_evidence=b"signed-evidence", market_id="over_2_5",
        artifact_digest="a" * 64, release_id="release-1",
        expected_current_release_id=None, idempotency_key="signed-2", now=NOW)
    assert result["reason"] == "deployment_authorization_missing_or_unconfigured"
    assert adapter.calls == []


def test_invalid_evidence_never_consumes_authorization_or_reaches_adapter():
    adapter, auth = FakeAdapter(), FakeAuthorizationVerifier()
    gate = SignedEvidenceDeploymentGate(
        adapter=adapter, evidence_verifier=FakeManagedVerifier(error="untrusted"),
        deployment_authorization_verifier=auth)
    result = gate.deploy(
        signed_evidence=b"bad", deployment_authorization=b"auth",
        market_id="over_2_5", artifact_digest="a" * 64, release_id="release-1",
        expected_current_release_id=None, idempotency_key="signed-3", now=NOW)
    assert result["reason"] == "signed_release_evidence_rejected"
    assert auth.calls == [] and adapter.calls == []


def test_invalid_authorization_never_reaches_deployment():
    adapter = FakeAdapter()
    gate = SignedEvidenceDeploymentGate(
        adapter=adapter, evidence_verifier=FakeManagedVerifier(),
        deployment_authorization_verifier=FakeAuthorizationVerifier(error="scope mismatch"))
    result = gate.deploy(
        signed_evidence=b"evidence", deployment_authorization=b"bad",
        market_id="over_2_5", artifact_digest="a" * 64, release_id="release-1",
        expected_current_release_id=None, idempotency_key="signed-4", now=NOW)
    assert result["reason"] == "deployment_authorization_rejected"
    assert adapter.calls == []


@pytest.mark.parametrize(
    ("adapter", "verifier", "message"),
    [
        (object(), FakeManagedVerifier(), "deployment core must provide internal verified-evidence execution"),
        (FakeAdapter(), object(), "evidence verifier must provide verify"),
    ],
)
def test_signed_gate_rejects_missing_dependency_contract(adapter, verifier, message):
    with pytest.raises(TypeError, match=message):
        SignedEvidenceDeploymentGate(adapter=adapter, evidence_verifier=verifier)
