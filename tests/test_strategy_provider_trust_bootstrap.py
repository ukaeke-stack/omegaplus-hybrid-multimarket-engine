import base64
import json

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from omegaplus_engine.strategy.provider_trust_bootstrap import (
    load_managed_provider_trust_runtime,
)


def _write_json(path, value):
    path.write_text(json.dumps(value), encoding="utf-8")
    return str(path)


def _fixtures(tmp_path):
    provider = {
        "schema_version": 1,
        "store_id": "provider-authority",
        "version": 1,
        "keys": [{
            "key_id": "provider-key-1",
            "provider_id": "provider-a",
            "public_key_b64": base64.b64encode(b"p" * 32).decode("ascii"),
            "revoked": False,
        }],
    }
    root_key = Ed25519PrivateKey.generate()
    public = root_key.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    )
    roots = {
        "schema_version": 1,
        "store_id": "root-authority",
        "version": 1,
        "roots": [{
            "key_id": "root-key-1",
            "public_key_b64": base64.b64encode(public).decode("ascii"),
            "revoked": False,
            "not_before": None,
            "not_after": None,
        }],
    }
    provider_path = tmp_path / "provider.json"
    roots_path = tmp_path / "roots.json"
    _write_json(provider_path, provider)
    _write_json(roots_path, roots)
    config = {
        "schema_version": 1,
        "expected_provider_store_id": "provider-authority",
        "expected_signing_root_store_id": "root-authority",
        "provider_bootstrap_file": str(provider_path),
        "signing_root_bootstrap_file": str(roots_path),
        "provider_database": str(tmp_path / "provider.sqlite3"),
        "signing_root_database": str(tmp_path / "roots.sqlite3"),
    }
    config_path = tmp_path / "runtime.json"
    _write_json(config_path, config)
    return config_path, config


def test_protected_bootstrap_opens_managed_runtime(tmp_path):
    config_path, _ = _fixtures(tmp_path)
    runtime = load_managed_provider_trust_runtime(str(config_path))
    try:
        assert runtime.provider_snapshot().store_id == "provider-authority"
        assert runtime.signing_root_snapshot().store_id == "root-authority"
        assert runtime.audit_healthy()
    finally:
        runtime.close()


def test_config_rejects_unknown_fields(tmp_path):
    config_path, config = _fixtures(tmp_path)
    config["enable_production"] = True
    _write_json(config_path, config)
    with pytest.raises(ValueError, match="unknown or missing"):
        load_managed_provider_trust_runtime(str(config_path))


def test_bootstrap_rejects_group_or_world_writable_file(tmp_path):
    config_path, config = _fixtures(tmp_path)
    provider_path = tmp_path / "provider.json"
    provider_path.chmod(0o666)
    with pytest.raises(ValueError, match="group- or world-writable"):
        load_managed_provider_trust_runtime(str(config_path))


def test_config_rejects_symlink(tmp_path):
    config_path, config = _fixtures(tmp_path)
    link = tmp_path / "config-link.json"
    link.symlink_to(config_path)
    with pytest.raises(ValueError, match="non-symlink"):
        load_managed_provider_trust_runtime(str(link))


def test_runtime_config_requires_distinct_database_files(tmp_path):
    config_path, config = _fixtures(tmp_path)
    config["signing_root_database"] = config["provider_database"]
    _write_json(config_path, config)
    with pytest.raises(ValueError, match="must be distinct"):
        load_managed_provider_trust_runtime(str(config_path))
