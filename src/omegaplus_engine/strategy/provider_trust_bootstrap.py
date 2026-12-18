"""Protected-file bootstrap for the managed provider-trust runtime.

This is a local deployment adapter, not a managed secret store. It reads only
explicit absolute paths, rejects symlinks and group/world-writable trust inputs,
and never reads ambient environment variables or network resources.
"""
from __future__ import annotations

import json
import os
import stat
from pathlib import Path

from .provider_signing_roots import parse_signing_root_bundle
from .provider_trust_runtime import ManagedProviderTrustRuntime
from .provider_trust_store import parse_provider_trust_bundle


def _protected_file(value: object, field: str) -> tuple[Path, bytes]:
    if not isinstance(value, str) or not value:
        raise ValueError(f"{field} must be an absolute file path")
    path = Path(value)
    if not path.is_absolute() or path.is_symlink():
        raise ValueError(f"{field} must be an absolute non-symlink path")
    try:
        metadata = path.stat()
        if not stat.S_ISREG(metadata.st_mode):
            raise ValueError(f"{field} must be a regular file")
        if metadata.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
            raise ValueError(f"{field} must not be group- or world-writable")
        return path, path.read_bytes()
    except OSError as exc:
        raise ValueError(f"{field} cannot be read") from exc


def _database_path(value: object, field: str) -> str:
    if not isinstance(value, str) or not value:
        raise ValueError(f"{field} must be an absolute SQLite path")
    path = Path(value)
    if not path.is_absolute() or str(path) == ":memory:":
        raise ValueError(f"{field} must be an absolute durable SQLite path")
    if path.is_symlink() or not path.parent.is_dir():
        raise ValueError(f"{field} must have an existing non-symlink parent directory")
    parent_mode = path.parent.stat().st_mode
    if parent_mode & stat.S_IWOTH and not parent_mode & stat.S_ISVTX:
        raise ValueError(f"{field} parent directory must not be world-writable without a sticky bit")
    if path.exists():
        if not path.is_file() or path.stat().st_mode & (stat.S_IWGRP | stat.S_IWOTH):
            raise ValueError(f"{field} must be a regular, non-group/world-writable file")
    return str(path)


def load_managed_provider_trust_runtime(config_path: str) -> ManagedProviderTrustRuntime:
    """Load explicit protected bootstrap files and open the durable trust runtime.

    Config schema: schema_version, expected_provider_store_id,
    expected_signing_root_store_id, provider_bootstrap_file,
    signing_root_bootstrap_file, provider_database, signing_root_database.
    """
    _, raw = _protected_file(config_path, "config_path")
    try:
        config = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("runtime config must be UTF-8 JSON") from exc
    required = {
        "schema_version", "expected_provider_store_id",
        "expected_signing_root_store_id", "provider_bootstrap_file",
        "signing_root_bootstrap_file", "provider_database", "signing_root_database",
    }
    if not isinstance(config, dict) or set(config) != required:
        raise ValueError("runtime config has unknown or missing fields")
    if type(config["schema_version"]) is not int or config["schema_version"] != 1:
        raise ValueError("unsupported runtime config schema")
    for key in ("expected_provider_store_id", "expected_signing_root_store_id"):
        if not isinstance(config[key], str) or not config[key].strip():
            raise ValueError(f"{key} is required")
    _, provider_raw = _protected_file(config["provider_bootstrap_file"], "provider_bootstrap_file")
    _, roots_raw = _protected_file(config["signing_root_bootstrap_file"], "signing_root_bootstrap_file")
    provider_db = _database_path(config["provider_database"], "provider_database")
    roots_db = _database_path(config["signing_root_database"], "signing_root_database")
    if Path(provider_db).resolve() == Path(roots_db).resolve():
        raise ValueError("provider and signing-root databases must be distinct")
    provider_bootstrap = parse_provider_trust_bundle(provider_raw)
    signing_root_bootstrap = parse_signing_root_bundle(roots_raw)
    return ManagedProviderTrustRuntime(
        provider_bootstrap=provider_bootstrap,
        signing_root_bootstrap=signing_root_bootstrap,
        provider_database=provider_db,
        signing_root_database=roots_db,
        expected_provider_store_id=config["expected_provider_store_id"],
        expected_signing_root_store_id=config["expected_signing_root_store_id"],
    )
