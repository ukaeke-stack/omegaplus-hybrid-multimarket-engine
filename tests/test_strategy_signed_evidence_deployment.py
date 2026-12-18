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


def test_signed_gate_verifies_exact_market_and_artifact_before_deployment():
    adapter = FakeAdapter()
    verifier = FakeManagedVerifier()
    gate = SignedEvidenceDeploymentGate(adapter=adapter, evidence_verifier=verifier)
    result = gate.deploy(
        signed_evidence=b"signed-envelope",
        market_id="over_2_5",
        artifact_digest="a" * 64,
        release_id="release-1",
        expected_current_release_id=None,
        idempotency_key="signed-1",
        now=NOW,
    )
    assert result["reason"] == "adapter_disabled"
    assert verifier.calls[0][0] == b"signed-envelope"
    assert verifier.calls[0][1]["expected_market_id"] == "over_2_5"
    assert verifier.calls[0][1]["expected_artifact_digest"] == "a" * 64
    assert adapter.calls[0]["policy_evidence"] == "verified-release-evidence"


def test_invalid_or_untrusted_signed_evidence_never_reaches_deployment():
    adapter = FakeAdapter()
    verifier = FakeManagedVerifier(error="unknown or revoked signing root")
    gate = SignedEvidenceDeploymentGate(adapter=adapter, evidence_verifier=verifier)
    result = gate.deploy(
        signed_evidence=b"untrusted",
        market_id="over_2_5",
        artifact_digest="a" * 64,
        release_id="release-1",
        expected_current_release_id=None,
        idempotency_key="signed-2",
        now=NOW,
    )
    assert result["decision"] == "blocked"
    assert result["reason"] == "signed_release_evidence_rejected"
    assert adapter.calls == []


@pytest.mark.parametrize(
    ("adapter", "verifier", "message"),
    [
        (object(), FakeManagedVerifier(), "deployment core must provide internal verified-evidence execution"),
        (FakeAdapter(), object(), "verifier must provide verify"),
    ],
)
def test_signed_gate_rejects_missing_dependency_contract(adapter, verifier, message):
    with pytest.raises(TypeError, match=message):
        SignedEvidenceDeploymentGate(adapter=adapter, evidence_verifier=verifier)
