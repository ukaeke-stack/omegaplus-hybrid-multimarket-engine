import hashlib
import hmac
import json

import pytest

from omegaplus_engine.learning.cluster_assignment_provenance import (
    build_cluster_assignment_artifact,
)
from omegaplus_engine.learning.cross_window_cluster_identity import (
    verify_cross_window_cluster_identity_contract,
)


def artifact(assignment_id):
    ids = {f"fixture-{i}": f"cluster-{i // 2}" for i in range(40)}
    return build_cluster_assignment_artifact({
        "assignment_id": assignment_id,
        "assignment_method": "official round mapping",
        "method_version": "1",
        "source_reference": "https://league.example/data",
        "access_basis": "public official source",
        "created_at_utc": "2026-03-01T00:00:00Z",
    }, ids)


def signed_contract(earlier, later, key):
    payload = {
        "scope": "omegaplus_cross_window_cluster_identity_v1",
        "issuer": "trusted-league-office",
        "earlier_assignment_fingerprint": earlier["assignment_fingerprint"],
        "later_assignment_fingerprint": later["assignment_fingerprint"],
        "identity_namespace": "league-x/season-2026/official-round",
        "identity_contract_version": "1.0",
        "stable_cluster_ids": sorted(f"cluster-{i}" for i in range(20)),
        "issued_at_utc": "2026-03-02T00:00:00Z",
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"),
                           ensure_ascii=False, allow_nan=False).encode("utf-8")
    return {**payload, "signature": hmac.new(key, canonical, hashlib.sha256).hexdigest()}


def test_verifies_signed_common_identity_namespace_and_exact_cluster_set():
    earlier, later = artifact("early"), artifact("late")
    key = b"identity-contract-test-key-material-32-bytes"
    result = verify_cross_window_cluster_identity_contract(
        signed_contract(earlier, later, key), earlier, later,
        {"trusted-league-office": key},
    )
    assert result == {
        "issuer": "trusted-league-office",
        "identity_namespace": "league-x/season-2026/official-round",
        "identity_contract_version": "1.0",
        "stable_cluster_count": 20,
    }


def test_rejects_contract_bound_to_different_artifact():
    earlier, later = artifact("early"), artifact("late")
    other = artifact("other")
    key = b"identity-contract-test-key-material-32-bytes"
    with pytest.raises(ValueError, match="does not bind both"):
        verify_cross_window_cluster_identity_contract(
            signed_contract(earlier, later, key), earlier, other,
            {"trusted-league-office": key},
        )


def test_rejects_untrusted_issuer():
    earlier, later = artifact("early"), artifact("late")
    key = b"identity-contract-test-key-material-32-bytes"
    with pytest.raises(ValueError, match="issuer is not trusted"):
        verify_cross_window_cluster_identity_contract(
            signed_contract(earlier, later, key), earlier, later, {},
        )


def test_rejects_cluster_set_not_matching_both_artifacts():
    earlier, later = artifact("early"), artifact("late")
    key = b"identity-contract-test-key-material-32-bytes"
    contract = signed_contract(earlier, later, key)
    contract["stable_cluster_ids"].pop()
    with pytest.raises(ValueError, match="exactly match both"):
        verify_cross_window_cluster_identity_contract(
            contract, earlier, later, {"trusted-league-office": key},
        )


def test_rejects_modified_contract_signature():
    earlier, later = artifact("early"), artifact("late")
    key = b"identity-contract-test-key-material-32-bytes"
    contract = signed_contract(earlier, later, key)
    contract["identity_namespace"] = "different-namespace"
    with pytest.raises(ValueError, match="signature is invalid"):
        verify_cross_window_cluster_identity_contract(
            contract, earlier, later, {"trusted-league-office": key},
        )
