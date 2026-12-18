import copy
from datetime import datetime, timezone

import pytest

from omegaplus_engine.markets.provider_candidate_registry import ProviderCandidateRegistry
from omegaplus_engine.markets.provider_audit_integrity import create_provider_audit_integrity_checkpoint
from omegaplus_engine.markets.provider_audit_checkpoint_export import (
    export_provider_audit_checkpoint,
    verify_exported_provider_audit_checkpoint,
)


NOW = datetime(2026, 12, 18, 16, 0, tzinfo=timezone.utc)


def _registry(tmp_path):
    registry = ProviderCandidateRegistry(tmp_path / "registry.sqlite")
    create_provider_audit_integrity_checkpoint(
        registry, reviewer_id="human-auditor", reason="External archive test",
        created_at_utc=NOW,
    )
    return registry


def test_export_is_deterministic_and_verifiable(tmp_path):
    registry = _registry(tmp_path)
    first = export_provider_audit_checkpoint(registry)
    second = export_provider_audit_checkpoint(registry)
    assert first == second
    assert verify_exported_provider_audit_checkpoint(first)["valid"] is True


def test_export_detects_payload_tampering(tmp_path):
    envelope = export_provider_audit_checkpoint(_registry(tmp_path))
    changed = copy.deepcopy(envelope)
    changed["reason"] = "silently rewritten"
    result = verify_exported_provider_audit_checkpoint(changed)
    assert result == {
        "valid": False, "reason": "digest_mismatch",
        "envelope_sha256": result["envelope_sha256"],
    }


def test_export_verifier_rejects_extra_fields(tmp_path):
    envelope = export_provider_audit_checkpoint(_registry(tmp_path))
    envelope["unreviewed_field"] = "unexpected"
    assert verify_exported_provider_audit_checkpoint(envelope)["reason"] == "invalid_envelope_fields"


def test_export_rejects_unknown_checkpoint(tmp_path):
    registry = _registry(tmp_path)
    with pytest.raises(LookupError, match="does not exist"):
        export_provider_audit_checkpoint(registry, checkpoint_id=99)


def test_export_rejects_invalid_checkpoint_id(tmp_path):
    registry = _registry(tmp_path)
    with pytest.raises(ValueError, match="positive integer"):
        export_provider_audit_checkpoint(registry, checkpoint_id=True)
