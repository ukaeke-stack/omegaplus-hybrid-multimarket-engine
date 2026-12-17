import hashlib
import hmac
import json

import pytest

from omegaplus_engine.learning.cluster_assignment_attestation import (
    verify_cluster_assignment_attestation,
)
from omegaplus_engine.learning.cluster_assignment_provenance import (
    build_cluster_assignment_artifact,
)


def artifact():
    return build_cluster_assignment_artifact({
        "assignment_id": "rounds-2026",
        "assignment_method": "official matchweek mapping",
        "method_version": "1.0",
        "source_reference": "https://league.example/fixtures",
        "access_basis": "public official fixture list",
        "created_at_utc": "2026-03-01T10:00:00Z",
    }, {"fixture-a": "round-1", "fixture-b": "round-2"})


def signed_attestation(item, key, issuer="league-data-office"):
    payload = {
        "scope": "cluster_assignment_artifact_v1",
        "issuer": issuer,
        "artifact_fingerprint": item["assignment_fingerprint"],
        "issued_at_utc": "2026-03-02T10:00:00Z",
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"),
                           ensure_ascii=False, allow_nan=False).encode("utf-8")
    return {**payload, "signature": hmac.new(key, canonical, hashlib.sha256).hexdigest()}


def test_verifies_signature_using_out_of_band_trusted_issuer_key():
    item = artifact()
    key = b"trusted-test-key-material-at-least-32-bytes"
    attestation = signed_attestation(item, key)
    assert verify_cluster_assignment_attestation(
        attestation, item, {"league-data-office": key}
    ) == "league-data-office"


def test_rejects_untrusted_issuer():
    item = artifact()
    key = b"trusted-test-key-material-at-least-32-bytes"
    with pytest.raises(ValueError, match="not present in trusted key"):
        verify_cluster_assignment_attestation(
            signed_attestation(item, key), item, {}
        )


def test_rejects_tampered_artifact_binding():
    item = artifact()
    key = b"trusted-test-key-material-at-least-32-bytes"
    attestation = signed_attestation(item, key)
    other = dict(item, assignment_fingerprint="0" * 64)
    with pytest.raises(ValueError, match="does not bind"):
        verify_cluster_assignment_attestation(
            attestation, other, {"league-data-office": key}
        )


def test_rejects_modified_signature():
    item = artifact()
    key = b"trusted-test-key-material-at-least-32-bytes"
    attestation = signed_attestation(item, key)
    attestation["signature"] = "0" * 64
    with pytest.raises(ValueError, match="signature is invalid"):
        verify_cluster_assignment_attestation(
            attestation, item, {"league-data-office": key}
        )


def test_rejects_short_trust_key():
    item = artifact()
    attestation = signed_attestation(item, b"x" * 32)
    with pytest.raises(ValueError, match="not present in trusted key"):
        verify_cluster_assignment_attestation(
            attestation, item, {"league-data-office": b"short"}
        )
