import base64
import json
from datetime import datetime, timezone

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from omegaplus_engine.strategy.provider_signing_roots import (
    ProviderSigningRootManager, SigningRootSnapshot, SigningRoot,
    encode_signing_root_bundle, parse_signing_root_bundle, signed_root_update,
)


def keypair():
    private = Ed25519PrivateKey.generate()
    public = private.public_key().public_bytes(
        encoding=serialization.Encoding.Raw, format=serialization.PublicFormat.Raw)
    return private, public


def root(key_id, public, revoked=False, not_before=None, not_after=None):
    return SigningRoot(key_id, public, revoked, not_before, not_after)


def bundle(version, roots):
    return SigningRootSnapshot("root-store", version, tuple(roots))


def test_root_rotation_overlap_revocation_and_restart(tmp_path):
    old_private, old_public = keypair()
    new_private, new_public = keypair()
    db = str(tmp_path / "roots.sqlite")
    manager = ProviderSigningRootManager(bundle(1, [root("root-old", old_public)]), database=db)

    overlap = bundle(2, [root("root-old", old_public), root("root-new", new_public)])
    manager.replace_signed(signed_root_update(encode_signing_root_bundle(overlap), old_private, "root-old"))
    assert manager.resolve("root-old") == old_public
    assert manager.resolve("root-new") == new_public

    rotated = bundle(3, [root("root-old", old_public, True), root("root-new", new_public)])
    manager.replace_signed(signed_root_update(encode_signing_root_bundle(rotated), new_private, "root-new"))
    with pytest.raises(ValueError, match="revoked"):
        manager.resolve("root-old")
    assert manager.audit_chain_valid()
    persisted_snapshot = manager.snapshot()
    manager.close()

    reopened = ProviderSigningRootManager(persisted_snapshot, database=db)
    assert reopened.snapshot().version == 3
    with pytest.raises(ValueError, match="rejected"):
        reopened.replace_signed(signed_root_update(encode_signing_root_bundle(
            bundle(4, [root("root-old", old_public), root("root-new", new_public)])),
            old_private, "root-old"))
    reopened.close()


def test_root_key_id_rebinding_and_rollback_are_rejected(tmp_path):
    signer, public = keypair()
    _, other_public = keypair()
    manager = ProviderSigningRootManager(bundle(1, [root("root-a", public)]),
                                         database=str(tmp_path / "roots.sqlite"))
    rebound = bundle(2, [root("root-a", other_public)])
    with pytest.raises(ValueError, match="rebound"):
        manager.replace_signed(signed_root_update(encode_signing_root_bundle(rebound), signer, "root-a"))
    rollback = bundle(1, [root("root-a", public)])
    with pytest.raises(ValueError, match="version must increase"):
        manager.replace_signed(signed_root_update(encode_signing_root_bundle(rollback), signer, "root-a"))
    assert manager.snapshot().version == 1
    manager.close()


def test_root_validity_windows_require_aware_time_and_enforce_bounds(tmp_path):
    signer, public = keypair()
    manager = ProviderSigningRootManager(bundle(1, [root(
        "root-a", public, not_before="2030-01-01T00:00:00Z",
        not_after="2031-01-01T00:00:00+00:00")]), database=str(tmp_path / "roots.sqlite"))
    with pytest.raises(ValueError, match="not yet valid"):
        manager.resolve("root-a", now=datetime(2029, 12, 31, tzinfo=timezone.utc))
    assert manager.resolve("root-a", now=datetime(2030, 6, 1, tzinfo=timezone.utc)) == public
    with pytest.raises(ValueError, match="expired"):
        manager.resolve("root-a", now=datetime(2031, 1, 1, tzinfo=timezone.utc))
    with pytest.raises(ValueError, match="timezone-aware"):
        manager.resolve("root-a", now=datetime(2030, 6, 1))
    manager.close()


def test_root_bundle_rejects_naive_validity_timestamp():
    _, public = keypair()
    snapshot = bundle(1, [root("root-a", public, not_before="2030-01-01T00:00:00")])
    with pytest.raises(ValueError, match="UTC offset"):
        parse_signing_root_bundle(encode_signing_root_bundle(snapshot))
