import hashlib
import json

import pytest

from omegaplus_engine.strategy.evidence_manifest_resolver import (
    resolve_approved_hypothesis_manifest,
)


PROPOSAL = {
    "market_id": "over_2_5",
    "candidate_id": "candidate-17",
    "benchmark_id": "benchmark-v3",
    "evidence_fingerprint": "sha256:" + "a" * 64,
}


def manifest_for(proposal=None):
    return {
        **(proposal or PROPOSAL),
        "manifest_version": 1,
        "dataset_fingerprint": "sha256:" + "b" * 64,
        "source_snapshot_id": "snapshot-2026-12-01",
    }


class Resolver:
    def __init__(self, result):
        self.result = result
        self.calls = []

    def resolve(self, **identity):
        self.calls.append(identity)
        return self.result


def wrapped(manifest):
    encoded = json.dumps(manifest, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return {
        "manifest_id": "manifest-001",
        "manifest": manifest,
        "manifest_sha256": hashlib.sha256(encoded.encode("utf-8")).hexdigest(),
    }


def test_resolves_exact_identity_and_returns_immutable_snapshot():
    manifest = manifest_for()
    resolver = Resolver(wrapped(manifest))

    result = resolve_approved_hypothesis_manifest(PROPOSAL, resolver)

    assert resolver.calls == [PROPOSAL]
    assert result.manifest_id == "manifest-001"
    assert result.manifest == manifest
    result.manifest["candidate_id"] = "tampered"
    assert result.manifest["candidate_id"] == PROPOSAL["candidate_id"]


def test_missing_manifest_fails_closed():
    with pytest.raises(LookupError, match="no immutable evidence manifest"):
        resolve_approved_hypothesis_manifest(PROPOSAL, Resolver(None))


@pytest.mark.parametrize("field", ["market_id", "candidate_id", "benchmark_id", "evidence_fingerprint"])
def test_manifest_identity_mismatch_fails_closed(field):
    altered = manifest_for()
    altered[field] = "different-identity"
    with pytest.raises(ValueError, match=field):
        resolve_approved_hypothesis_manifest(PROPOSAL, Resolver(wrapped(altered)))


def test_manifest_digest_mismatch_fails_closed():
    result = wrapped(manifest_for())
    result["manifest_sha256"] = "0" * 64
    with pytest.raises(ValueError, match="SHA-256"):
        resolve_approved_hypothesis_manifest(PROPOSAL, Resolver(result))


def test_manifest_requires_stable_id_and_manifest_body():
    result = wrapped(manifest_for())
    result["manifest_id"] = " "
    with pytest.raises(ValueError, match="manifest_id"):
        resolve_approved_hypothesis_manifest(PROPOSAL, Resolver(result))

    result = wrapped(manifest_for())
    result["manifest"] = None
    with pytest.raises(ValueError, match="must be a mapping"):
        resolve_approved_hypothesis_manifest(PROPOSAL, Resolver(result))


def test_proposal_with_missing_identity_fails_before_resolver_call():
    resolver = Resolver(wrapped(manifest_for()))
    with pytest.raises(ValueError, match="benchmark_id"):
        resolve_approved_hypothesis_manifest(
            {key: value for key, value in PROPOSAL.items() if key != "benchmark_id"},
            resolver,
        )
    assert resolver.calls == []
