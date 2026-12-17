"""Versioned, fail-closed provider public-key trust configuration.

The loader accepts bytes from a caller-controlled trusted configuration source.
It never fetches network resources or reads ambient environment variables.
"""
from __future__ import annotations

import base64
import binascii
import json
import threading
from dataclasses import dataclass
from typing import Protocol

from .provider_response_signature import TrustedProviderKey


@dataclass(frozen=True)
class ProviderTrustStoreSnapshot:
    store_id: str
    version: int
    keys: tuple[TrustedProviderKey, ...]


class ProviderTrustConfigSource(Protocol):
    """Adapter contract for a managed secret/configuration service."""

    def read_trust_bundle(self) -> bytes: ...


def parse_provider_trust_bundle(raw: bytes) -> ProviderTrustStoreSnapshot:
    """Parse a strict versioned JSON bundle containing public keys only."""
    if not isinstance(raw, bytes) or not raw or len(raw) > 1_000_000:
        raise ValueError("trust bundle must be non-empty bytes no larger than 1 MB")
    try:
        document = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("trust bundle must be valid UTF-8 JSON") from exc
    if not isinstance(document, dict) or set(document) != {"schema_version", "store_id", "version", "keys"}:
        raise ValueError("trust bundle has unknown or missing top-level fields")
    if type(document["schema_version"]) is not int or document["schema_version"] != 1:
        raise ValueError("unsupported trust bundle schema version")
    store_id, version, entries = document["store_id"], document["version"], document["keys"]
    if not isinstance(store_id, str) or not store_id.strip():
        raise ValueError("store_id must be non-empty")
    if type(version) is not int or version < 1:
        raise ValueError("trust bundle version must be a positive integer")
    if not isinstance(entries, list) or not entries:
        raise ValueError("trust bundle must contain at least one key")
    keys: list[TrustedProviderKey] = []
    seen: set[str] = set()
    for entry in entries:
        if not isinstance(entry, dict) or set(entry) != {"key_id", "provider_id", "public_key_b64", "revoked"}:
            raise ValueError("invalid trust key entry fields")
        key_id, provider_id = entry["key_id"], entry["provider_id"]
        encoded, revoked = entry["public_key_b64"], entry["revoked"]
        if not isinstance(key_id, str) or not key_id.strip():
            raise ValueError("key_id must be non-empty")
        if key_id in seen:
            raise ValueError("duplicate trusted key id")
        seen.add(key_id)
        if not isinstance(provider_id, str) or not provider_id.strip():
            raise ValueError("provider_id must be non-empty")
        if type(revoked) is not bool:
            raise ValueError("revoked must be a boolean")
        if not isinstance(encoded, str) or not encoded:
            raise ValueError("public_key_b64 must be non-empty")
        try:
            public_key = base64.b64decode(encoded, validate=True)
        except (ValueError, binascii.Error) as exc:
            raise ValueError("public key is not valid base64") from exc
        if len(public_key) != 32:
            raise ValueError("Ed25519 public key must decode to exactly 32 bytes")
        keys.append(TrustedProviderKey(key_id, provider_id, public_key, revoked))
    return ProviderTrustStoreSnapshot(store_id, version, tuple(keys))


def load_provider_trust_bundle(source: ProviderTrustConfigSource) -> ProviderTrustStoreSnapshot:
    """Read configuration from an injected managed-source adapter."""
    if not callable(getattr(source, "read_trust_bundle", None)):
        raise TypeError("trust source must implement read_trust_bundle()")
    raw = source.read_trust_bundle()
    return parse_provider_trust_bundle(raw)


class ProviderTrustStoreManager:
    """Atomic in-process snapshot replacement with monotonic versions and sticky revocation."""

    def __init__(self, initial: ProviderTrustStoreSnapshot) -> None:
        if not isinstance(initial, ProviderTrustStoreSnapshot):
            raise TypeError("initial snapshot is required")
        self._validate(initial)
        self._snapshot = initial
        self._lock = threading.RLock()

    @staticmethod
    def _validate(snapshot: ProviderTrustStoreSnapshot) -> None:
        if not snapshot.store_id.strip() or snapshot.version < 1 or not snapshot.keys:
            raise ValueError("incomplete trust store snapshot")
        ids = [key.key_id for key in snapshot.keys]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate trusted key id")

    def snapshot(self) -> ProviderTrustStoreSnapshot:
        with self._lock:
            return self._snapshot

    def replace(self, candidate: ProviderTrustStoreSnapshot) -> None:
        """Accept only a newer snapshot; a revoked key ID can never be re-enabled."""
        if not isinstance(candidate, ProviderTrustStoreSnapshot):
            raise TypeError("candidate snapshot is required")
        self._validate(candidate)
        with self._lock:
            current = self._snapshot
            if candidate.store_id != current.store_id:
                raise ValueError("trust store identity cannot change")
            if candidate.version <= current.version:
                raise ValueError("trust store version must increase")
            old = {key.key_id: key for key in current.keys}
            new = {key.key_id: key for key in candidate.keys}
            for key_id, previous in old.items():
                replacement = new.get(key_id)
                if previous.revoked and replacement is not None and not replacement.revoked:
                    raise ValueError("revoked key IDs cannot be re-enabled")
                if replacement is not None and replacement.provider_id != previous.provider_id:
                    raise ValueError("key identity cannot be rebound to another provider")
            self._snapshot = candidate
