from datetime import datetime, timezone
import sqlite3

import pytest

from omegaplus_engine.strategy.artifact_registry import SQLiteArtifactRegistry


KEY = b"k" * 32
NOW = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)


def register(registry, **overrides):
    values = {
        "artifact": b"trained-model-bytes-v1",
        "market_id": "over_2_5",
        "model_version": "1.0.0",
        "dataset_lineage": ("dataset:season-2025",),
        "evaluation_policy_version": "policy:over25-v1",
        "evidence_refs": ("holdout:abc", "shadow:def"),
        "signer_key_id": "test-key-1",
        "signing_key": KEY,
        "created_at": NOW,
    }
    values.update(overrides)
    return registry.register(**values)


def test_register_and_verify_content_addressed_signed_artifact():
    registry = SQLiteArtifactRegistry()
    manifest = register(registry)
    result = registry.verify(
        manifest.artifact_digest, market_id="over_2_5",
        verification_keys={"test-key-1": KEY},
    )
    assert result["valid"] is True
    assert result["artifact_digest"] == manifest.artifact_digest
    assert manifest.signature_algorithm == "HMAC-SHA256"


def test_market_isolation_blocks_cross_market_verification():
    registry = SQLiteArtifactRegistry()
    manifest = register(registry)
    result = registry.verify(
        manifest.artifact_digest, market_id="draw",
        verification_keys={"test-key-1": KEY},
    )
    assert result == {"valid": False, "reason": "market_mismatch"}


def test_wrong_key_and_missing_key_fail_closed():
    registry = SQLiteArtifactRegistry()
    manifest = register(registry)
    assert registry.verify(
        manifest.artifact_digest, market_id="over_2_5",
        verification_keys={"test-key-1": b"x" * 32},
    )["reason"] == "signature_invalid"
    assert registry.verify(
        manifest.artifact_digest, market_id="over_2_5", verification_keys={}
    )["reason"] == "verification_key_unavailable"


def test_duplicate_digest_cannot_be_rebound_to_another_market():
    registry = SQLiteArtifactRegistry()
    register(registry)
    with pytest.raises(ValueError, match="already registered"):
        register(registry, market_id="draw")


def test_registry_rejects_update_and_delete():
    registry = SQLiteArtifactRegistry()
    manifest = register(registry)
    with pytest.raises(sqlite3.IntegrityError):
        registry._db.execute(
            "UPDATE model_artifacts SET market_id='draw' WHERE digest=?",
            (manifest.artifact_digest,),
        )
    registry._db.rollback()
    with pytest.raises(sqlite3.IntegrityError):
        registry._db.execute(
            "DELETE FROM model_artifacts WHERE digest=?", (manifest.artifact_digest,)
        )
    registry._db.rollback()


def test_rollback_plan_requires_authorization_and_verified_market_bound_target():
    registry = SQLiteArtifactRegistry()
    manifest = register(registry)
    args = {
        "target_digest": manifest.artifact_digest, "market_id": "over_2_5",
        "verification_keys": {"test-key-1": KEY},
        "current_release_id": "release-new", "target_release_id": "release-old",
    }
    assert registry.verified_rollback_plan(**args, authorized=False)["decision"] == "blocked"
    plan = registry.verified_rollback_plan(**args, authorized=True)
    assert plan["decision"] == "rollback_plan_verified_not_executed"
    assert plan["verification"]["valid"] is True


def test_rollback_plan_blocks_invalid_target_and_same_release():
    registry = SQLiteArtifactRegistry()
    args = {
        "target_digest": "missing", "market_id": "over_2_5",
        "verification_keys": {"test-key-1": KEY}, "current_release_id": "same",
        "target_release_id": "same", "authorized": True,
    }
    assert registry.verified_rollback_plan(**args)["reason"] == "artifact_not_found"
    manifest = register(registry)
    args.update(target_digest=manifest.artifact_digest)
    assert registry.verified_rollback_plan(**args)["reason"] == "target_is_current_release"


@pytest.mark.parametrize("changes", [
    {"artifact": b""}, {"signing_key": b"short"}, {"dataset_lineage": ()},
    {"evidence_refs": ()}, {"created_at": datetime(2026, 12, 17)},
])
def test_invalid_registration_inputs_are_rejected(changes):
    registry = SQLiteArtifactRegistry()
    with pytest.raises(ValueError):
        register(registry, **changes)
