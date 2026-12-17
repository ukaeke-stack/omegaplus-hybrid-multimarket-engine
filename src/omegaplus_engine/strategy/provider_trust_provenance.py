"""Authenticated provider trust-bundle provenance and tamper-evident audit."""
from __future__ import annotations

import base64
import binascii
import hashlib
import json
import sqlite3
import threading
from dataclasses import dataclass
from typing import Mapping\nfrom datetime import datetime

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from .provider_trust_store import ProviderTrustStoreSnapshot, parse_provider_trust_bundle

_DOMAIN = b"OMEGAPLUS-PROVIDER-TRUST-BUNDLE-V1\\x00"


def _b64(value: object, field: str) -> bytes:
    if not isinstance(value, str) or not value:
        raise ValueError(f"{field} must be non-empty base64")
    try:
        return base64.b64decode(value, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ValueError(f"{field} is malformed base64") from exc


def verify_signed_provider_trust_bundle(
    raw: bytes, *, trusted_signing_keys: Mapping[str, bytes] | None = None,
    signing_root_manager=None, now: datetime | None = None,
) -> ProviderTrustStoreSnapshot:
    """Verify an Ed25519-signed wrapper before parsing its embedded public-key bundle."""
    if not isinstance(raw, bytes) or not raw or len(raw) > 1_500_000:
        raise ValueError("signed trust bundle must be non-empty bytes no larger than 1.5 MB")
    try:
        wrapper = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("signed trust wrapper must be valid UTF-8 JSON") from exc
    if not isinstance(wrapper, dict) or set(wrapper) != {
        "schema_version", "signing_key_id", "payload_b64", "signature_b64"
    }:
        raise ValueError("signed trust wrapper has unknown or missing fields")
    if type(wrapper["schema_version"]) is not int or wrapper["schema_version"] != 1:
        raise ValueError("unsupported signed trust wrapper version")
    key_id = wrapper["signing_key_id"]
    if not isinstance(key_id, str) or not key_id.strip():
        raise ValueError("signing_key_id must be non-empty")
    if (trusted_signing_keys is None) == (signing_root_manager is None):
        raise ValueError("provide exactly one trusted key mapping or managed signing-root manager")
    if signing_root_manager is not None:
        resolver = getattr(signing_root_manager, "resolve", None)
        if not callable(resolver):
            raise TypeError("signing_root_manager must implement resolve()")
        public_bytes = resolver(key_id, now=now)
    else:
        public_bytes = trusted_signing_keys.get(key_id)
    if not isinstance(public_bytes, bytes) or len(public_bytes) != 32:
        raise ValueError("unknown or invalid trust-bundle signing key")
    payload = _b64(wrapper["payload_b64"], "payload_b64")
    signature = _b64(wrapper["signature_b64"], "signature_b64")
    if len(signature) != 64:
        raise ValueError("Ed25519 signature must be exactly 64 bytes")
    try:
        Ed25519PublicKey.from_public_bytes(public_bytes).verify(
            signature, _DOMAIN + payload
        )
    except (InvalidSignature, ValueError) as exc:
        raise ValueError("trust-bundle signature verification failed") from exc
    return parse_provider_trust_bundle(payload)


@dataclass(frozen=True)
class TrustAuditEvent:
    sequence: int
    event_type: str
    store_id: str
    version: int
    payload_digest: str
    previous_hash: str
    event_hash: str


class SQLiteProviderTrustAudit:
    """Append-only, hash-chained audit journal for accepted/rejected trust updates."""

    def __init__(self, database: str) -> None:
        if not isinstance(database, str) or not database.strip():
            raise ValueError("database path is required")
        self._db = sqlite3.connect(database, timeout=10.0, check_same_thread=False)
        self._lock = threading.RLock()
        if database != ":memory:":
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.execute("PRAGMA synchronous=FULL")
        self._db.execute("""
            CREATE TABLE IF NOT EXISTS provider_trust_audit (
                sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                event_type TEXT NOT NULL,
                store_id TEXT NOT NULL,
                version INTEGER NOT NULL,
                payload_digest TEXT NOT NULL,
                previous_hash TEXT NOT NULL,
                event_hash TEXT NOT NULL UNIQUE
            )
        """)
        self._db.executescript("""
            CREATE TRIGGER IF NOT EXISTS provider_trust_audit_no_update
            BEFORE UPDATE ON provider_trust_audit BEGIN
                SELECT RAISE(ABORT, 'trust audit is append-only');
            END;
            CREATE TRIGGER IF NOT EXISTS provider_trust_audit_no_delete
            BEFORE DELETE ON provider_trust_audit BEGIN
                SELECT RAISE(ABORT, 'trust audit is append-only');
            END;
        """)
        self._db.commit()

    @staticmethod
    def _hash(sequence: int, event_type: str, store_id: str, version: int,
              payload_digest: str, previous_hash: str) -> str:
        canonical = json.dumps({
            "sequence": sequence, "event_type": event_type, "store_id": store_id,
            "version": version, "payload_digest": payload_digest,
            "previous_hash": previous_hash,
        }, sort_keys=True, separators=(",", ":")).encode()
        return hashlib.sha256(b"OMEGAPLUS-TRUST-AUDIT-V1\\x00" + canonical).hexdigest()

    def append(self, *, event_type: str, store_id: str, version: int,
               payload: bytes) -> TrustAuditEvent:
        if event_type not in {"accepted", "rejected"}:
            raise ValueError("event_type must be accepted or rejected")
        if not isinstance(store_id, str) or not store_id.strip():
            raise ValueError("store_id is required")
        if type(version) is not int or version < 1 or not isinstance(payload, bytes):
            raise ValueError("version and payload are invalid")
        digest = hashlib.sha256(payload).hexdigest()
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                row = self._db.execute(
                    "SELECT sequence, event_hash FROM provider_trust_audit ORDER BY sequence DESC LIMIT 1"
                ).fetchone()
                previous = row[1] if row else "0" * 64
                sequence = (row[0] + 1) if row else 1
                event_hash = self._hash(sequence, event_type, store_id, version, digest, previous)
                self._db.execute(
                    """INSERT INTO provider_trust_audit
                    (sequence,event_type,store_id,version,payload_digest,previous_hash,event_hash)
                    VALUES(?,?,?,?,?,?,?)""",
                    (sequence, event_type, store_id, version, digest, previous, event_hash),
                )
                self._db.commit()
            except Exception:
                self._db.rollback()
                raise
        return TrustAuditEvent(sequence, event_type, store_id, version, digest, previous, event_hash)

    def verify_chain(self) -> bool:
        with self._lock:
            rows = self._db.execute(
                """SELECT sequence,event_type,store_id,version,payload_digest,previous_hash,event_hash
                FROM provider_trust_audit ORDER BY sequence"""
            ).fetchall()
        previous = "0" * 64
        for expected_sequence, row in enumerate(rows, start=1):
            sequence, event_type, store_id, version, digest, prior, event_hash = row
            if sequence != expected_sequence or prior != previous:
                return False
            if self._hash(sequence, event_type, store_id, version, digest, prior) != event_hash:
                return False
            previous = event_hash
        return True

    def events(self) -> tuple[TrustAuditEvent, ...]:
        with self._lock:
            rows = self._db.execute(
                """SELECT sequence,event_type,store_id,version,payload_digest,previous_hash,event_hash
                FROM provider_trust_audit ORDER BY sequence"""
            ).fetchall()
        return tuple(TrustAuditEvent(*row) for row in rows)

    def close(self) -> None:
        with self._lock:
            self._db.close()
