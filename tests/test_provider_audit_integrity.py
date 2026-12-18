from datetime import datetime, timezone

import pytest

from omegaplus_engine.markets.provider_candidate_registry import ProviderCandidateRegistry
from omegaplus_engine.markets.provider_audit_integrity import (
    create_provider_audit_integrity_checkpoint,
    verify_provider_audit_integrity,
)


NOW = datetime(2026, 12, 18, 15, 0, tzinfo=timezone.utc)


def _registry(tmp_path):
    return ProviderCandidateRegistry(tmp_path / "registry.sqlite")


def _insert_failure(registry, adapter="adapter-a"):
    with registry._connect() as db:
        db.execute(
            """INSERT INTO provider_discovery_failures
               (adapter_id,query,error_code,disposition,observed_at_utc)
               VALUES(?,?,?,?,?)""",
            (adapter, "public api docs", "timeout", "retry_later", NOW.isoformat()),
        )


def _checkpoint(registry):
    return create_provider_audit_integrity_checkpoint(
        registry, reviewer_id="human-reviewer",
        reason="Quarterly audit baseline", created_at_utc=NOW,
    )


def test_no_checkpoint_is_explicitly_unanchored(tmp_path):
    assert verify_provider_audit_integrity(_registry(tmp_path))["status"] == "unanchored"


def test_checkpoint_verifies_unchanged_ledgers(tmp_path):
    registry = _registry(tmp_path)
    _insert_failure(registry)
    checkpoint_id = _checkpoint(registry)
    result = verify_provider_audit_integrity(registry)
    assert result["status"] == "verified"
    assert result["checkpoint_id"] == checkpoint_id
    assert result["tables"]["provider_discovery_failures"]["checkpoint_rows"] == 1


def test_new_rows_after_checkpoint_are_not_misreported_as_tampering(tmp_path):
    registry = _registry(tmp_path)
    _insert_failure(registry)
    _checkpoint(registry)
    _insert_failure(registry, adapter="adapter-b")
    result = verify_provider_audit_integrity(registry)
    assert result["status"] == "new_events"
    assert result["tables"]["provider_discovery_failures"]["status"] == "new_rows_since_checkpoint"


def test_changed_checkpointed_row_is_detected_even_if_trigger_is_bypassed(tmp_path):
    registry = _registry(tmp_path)
    _insert_failure(registry)
    _checkpoint(registry)
    with registry._connect() as db:
        db.execute("DROP TRIGGER provider_discovery_failures_no_update")
        db.execute("UPDATE provider_discovery_failures SET error_code='rewritten' WHERE failure_id=1")
    result = verify_provider_audit_integrity(registry)
    assert result["status"] == "tampered"
    assert result["tables"]["provider_discovery_failures"]["status"] == "content_mismatch"


def test_deleted_checkpointed_row_is_detected(tmp_path):
    registry = _registry(tmp_path)
    _insert_failure(registry)
    _checkpoint(registry)
    with registry._connect() as db:
        db.execute("DROP TRIGGER provider_discovery_failures_no_delete")
        db.execute("DELETE FROM provider_discovery_failures WHERE failure_id=1")
    result = verify_provider_audit_integrity(registry)
    assert result["status"] == "tampered"
    assert result["tables"]["provider_discovery_failures"]["status"] == "rows_missing"


@pytest.mark.parametrize("reviewer", ["", "automated-audit", "system-job", "bot-7"])
def test_checkpoint_requires_human_attribution(tmp_path, reviewer):
    with pytest.raises(ValueError):
        create_provider_audit_integrity_checkpoint(
            _registry(tmp_path), reviewer_id=reviewer,
            reason="baseline", created_at_utc=NOW,
        )


def test_checkpoint_requires_reason(tmp_path):
    with pytest.raises(ValueError, match="reason"):
        create_provider_audit_integrity_checkpoint(
            _registry(tmp_path), reviewer_id="reviewer",
            reason=" ", created_at_utc=NOW,
        )
