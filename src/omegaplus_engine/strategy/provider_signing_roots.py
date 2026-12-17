"""Durable, versioned Ed25519 signing-root lifecycle for provider trust updates.

Bootstrap roots are supplied out of band. Subsequent root-set changes must be
signed by a currently active root; no private key material is accepted here.
"""
from __future__ import annotations

import base64
import binascii
from contextlib import contextmanager
import hashlib
import json
import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Mapping

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

_DOMAIN = b"OMEGAPLUS-SIGNING-ROOT-SET-V1\\x00"


@dataclass(frozen=True)
class SigningRoot:
    key_id: str
    public_key: bytes
    revoked: bool = False
    not_before: str | None = None
    not_after: str | None = None


@dataclass(frozen=True)
class SigningRootSnapshot:
    store_id: str
    version: int
    roots: tuple[SigningRoot, ...]


def _utc(value: str | None, field: str) -> datetime | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"{field} must be an ISO-8601 string or null")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field} must be valid ISO-8601") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must include a UTC offset")
    return parsed.astimezone(timezone.utc)


def parse_signing_root_bundle(raw: bytes) -> SigningRootSnapshot:
    if not isinstance(raw, bytes) or not raw or len(raw) > 256_000:
        raise ValueError("root bundle must be non-empty bytes no larger than 256 KB")
    try:
        doc = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("root bundle must be UTF-8 JSON") from exc
    if not isinstance(doc, dict) or set(doc) != {"schema_version", "store_id", "version", "roots"}:
        raise ValueError("root bundle has unknown or missing fields")
    if type(doc["schema_version"]) is not int or doc["schema_version"] != 1:
        raise ValueError("unsupported root bundle schema")
    if not isinstance(doc["store_id"], str) or not doc["store_id"].strip():
        raise ValueError("root store_id is required")
    if type(doc["version"]) is not int or doc["version"] < 1:
        raise ValueError("root version must be positive")
    if not isinstance(doc["roots"], list) or not doc["roots"]:
        raise ValueError("at least one root entry is required")
    roots, seen, active = [], set(), 0
    for item in doc["roots"]:
        if not isinstance(item, dict) or set(item) != {
            "key_id", "public_key_b64", "revoked", "not_before", "not_after"
        }:
            raise ValueError("root entry has unknown or missing fields")
        key_id = item["key_id"]
        if not isinstance(key_id, str) or not key_id.strip() or key_id in seen:
            raise ValueError("root key IDs must be unique non-empty strings")
        seen.add(key_id)
        if type(item["revoked"]) is not bool:
            raise ValueError("root revoked must be boolean")
        encoded = item["public_key_b64"]
        if not isinstance(encoded, str) or not encoded:
            raise ValueError("root public key is required")
        try:
            public = base64.b64decode(encoded, validate=True)
        except (ValueError, binascii.Error) as exc:
            raise ValueError("root public key is malformed base64") from exc
        if len(public) != 32:
            raise ValueError("Ed25519 root public key must be 32 bytes")
        start, end = _utc(item["not_before"], "not_before"), _utc(item["not_after"], "not_after")
        if start and end and start >= end:
            raise ValueError("root validity interval is empty")
        if not item["revoked"]:
            active += 1
        roots.append(SigningRoot(key_id, public, item["revoked"], item["not_before"], item["not_after"]))
    if not active:
        raise ValueError("root bundle must retain at least one non-revoked root")
    return SigningRootSnapshot(doc["store_id"], doc["version"], tuple(roots))


def encode_signing_root_bundle(snapshot: SigningRootSnapshot) -> bytes:
    doc = {
        "schema_version": 1, "store_id": snapshot.store_id, "version": snapshot.version,
        "roots": [{
            "key_id": r.key_id, "public_key_b64": base64.b64encode(r.public_key).decode("ascii"),
            "revoked": r.revoked, "not_before": r.not_before, "not_after": r.not_after,
        } for r in snapshot.roots],
    }
    return json.dumps(doc, sort_keys=True, separators=(",", ":")).encode()


def signed_root_update(payload: bytes, signer, key_id: str) -> bytes:
    """Utility for integrations/tests; signer is an externally held private-key object."""
    signature = signer.sign(_DOMAIN + payload)
    return json.dumps({
        "schema_version": 1, "signing_key_id": key_id,
        "payload_b64": base64.b64encode(payload).decode("ascii"),
        "signature_b64": base64.b64encode(signature).decode("ascii"),
    }, sort_keys=True, separators=(",", ":")).encode()


class ProviderSigningRootManager:
    """SQLite-persisted root rotation; bootstrap trust must be provisioned out of band."""

    def __init__(self, initial: SigningRootSnapshot, *, database: str):
        if not isinstance(initial, SigningRootSnapshot):
            raise TypeError("initial root snapshot is required")
        if not isinstance(database, str) or not database.strip():
            raise ValueError("durable database path is required")
        self._validate(initial)
        self._lock = threading.RLock()
        self._db = sqlite3.connect(database, timeout=10.0, check_same_thread=False)
        if database != ":memory:":
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.execute("PRAGMA synchronous=FULL")
        self._db.execute("""CREATE TABLE IF NOT EXISTS provider_signing_roots (
            singleton INTEGER PRIMARY KEY CHECK(singleton=1),
            store_id TEXT NOT NULL, version INTEGER NOT NULL, bundle BLOB NOT NULL)""")
        self._db.execute("""CREATE TABLE IF NOT EXISTS provider_signing_root_audit (
            sequence INTEGER PRIMARY KEY AUTOINCREMENT, version INTEGER NOT NULL,
            digest TEXT NOT NULL, previous_hash TEXT NOT NULL, event_hash TEXT NOT NULL UNIQUE)""")
        self._db.executescript("""
            CREATE TRIGGER IF NOT EXISTS provider_signing_root_audit_no_update
            BEFORE UPDATE ON provider_signing_root_audit BEGIN
                SELECT RAISE(ABORT, 'signing-root audit is append-only');
            END;
            CREATE TRIGGER IF NOT EXISTS provider_signing_root_audit_no_delete
            BEFORE DELETE ON provider_signing_root_audit BEGIN
                SELECT RAISE(ABORT, 'signing-root audit is append-only');
            END;
        """)
        self._db.commit()
        row = self._db.execute("SELECT store_id,version,bundle FROM provider_signing_roots WHERE singleton=1").fetchone()
        if row is None:
            self._db.execute("INSERT INTO provider_signing_roots VALUES(1,?,?,?)",
                             (initial.store_id, initial.version, encode_signing_root_bundle(initial)))
            self._db.commit()
        else:
            persisted = parse_signing_root_bundle(row[2])
            if persisted.store_id != initial.store_id or initial.version < persisted.version:
                raise ValueError("root bootstrap identity mismatch or rollback")
        self._snapshot()

    @staticmethod
    def _validate(snapshot: SigningRootSnapshot):
        if not snapshot.store_id.strip() or type(snapshot.version) is not int or snapshot.version < 1:
            raise ValueError("invalid root snapshot")
        parse_signing_root_bundle(encode_signing_root_bundle(snapshot))

    def snapshot(self) -> SigningRootSnapshot:
        with self._lock:
            return self._snapshot()

    def _snapshot(self) -> SigningRootSnapshot:
        row = self._db.execute("SELECT bundle FROM provider_signing_roots WHERE singleton=1").fetchone()
        if row is None:
            raise RuntimeError("durable signing-root state is missing")
        return parse_signing_root_bundle(row[0])

    @contextmanager
    def verification_lease(self):
        """Hold root state stable through a dependent trust-store transaction."""
        with self._lock:
            yield self

    def resolve(self, key_id: str, *, now: datetime | None = None) -> bytes:
        now = now or datetime.now(timezone.utc)
        if now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("verification time must be timezone-aware")
        with self._lock:
            root = next((r for r in self._snapshot().roots if r.key_id == key_id), None)
        if root is None or root.revoked:
            raise ValueError("unknown or revoked signing root")
        instant = now.astimezone(timezone.utc)
        start, end = _utc(root.not_before, "not_before"), _utc(root.not_after, "not_after")
        if start and instant < start:
            raise ValueError("signing root is not yet valid")
        if end and instant >= end:
            raise ValueError("signing root has expired")
        return root.public_key

    def replace_signed(self, raw: bytes, *, now: datetime | None = None) -> None:
        # Hold the lock through signer resolution, verification, and commit so
        # concurrent revocation cannot race a previously resolved root key.
        with self._lock:
            self._replace_signed_locked(raw, now=now)

    def _replace_signed_locked(self, raw: bytes, *, now: datetime | None = None) -> None:
        if not isinstance(raw, bytes) or not raw or len(raw) > 400_000:
            raise ValueError("signed root update must be non-empty bytes")
        try:
            wrapper = json.loads(raw.decode("utf-8"))
            if not isinstance(wrapper, dict) or set(wrapper) != {
                "schema_version", "signing_key_id", "payload_b64", "signature_b64"
            } or type(wrapper["schema_version"]) is not int or wrapper["schema_version"] != 1:
                raise ValueError("invalid signed root wrapper")
            key_id = wrapper["signing_key_id"]
            if not isinstance(key_id, str) or not key_id.strip():
                raise ValueError("signing key ID is required")
            public = self.resolve(key_id, now=now)
            payload = base64.b64decode(wrapper["payload_b64"], validate=True)
            signature = base64.b64decode(wrapper["signature_b64"], validate=True)
            if len(signature) != 64:
                raise ValueError("invalid Ed25519 signature length")
            Ed25519PublicKey.from_public_bytes(public).verify(signature, _DOMAIN + payload)
            candidate = parse_signing_root_bundle(payload)
        except (InvalidSignature, ValueError, TypeError, KeyError, binascii.Error) as exc:
            raise ValueError("signed root update rejected") from exc
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                current = self._snapshot()
                self._validate_transition(current, candidate)
                digest = hashlib.sha256(raw).hexdigest()
                row = self._db.execute("SELECT sequence,event_hash FROM provider_signing_root_audit ORDER BY sequence DESC LIMIT 1").fetchone()
                seq, previous = ((row[0] + 1, row[1]) if row else (1, "0" * 64))
                event_hash = hashlib.sha256(
                    f"OMEGAPLUS-ROOT-AUDIT-V1|{seq}|{candidate.version}|{digest}|{previous}".encode()
                ).hexdigest()
                self._db.execute("UPDATE provider_signing_roots SET store_id=?,version=?,bundle=? WHERE singleton=1",
                                 (candidate.store_id, candidate.version, encode_signing_root_bundle(candidate)))
                self._db.execute("INSERT INTO provider_signing_root_audit VALUES(?,?,?,?,?)",
                                 (seq, candidate.version, digest, previous, event_hash))
                self._db.commit()
            except Exception:
                self._db.rollback()
                raise

    @staticmethod
    def _validate_transition(current: SigningRootSnapshot, candidate: SigningRootSnapshot):
        if candidate.store_id != current.store_id or candidate.version <= current.version:
            raise ValueError("root store identity is fixed and version must increase")
        old = {r.key_id: r for r in current.roots}
        new = {r.key_id: r for r in candidate.roots}
        for key_id, previous in old.items():
            replacement = new.get(key_id)
            if replacement is None:
                raise ValueError("root IDs cannot be deleted; revoke them instead")
            if replacement.public_key != previous.public_key:
                raise ValueError("root key IDs cannot be rebound to different public keys")
            if previous.revoked and not replacement.revoked:
                raise ValueError("revoked roots cannot be reactivated")
        if not any(not r.revoked for r in candidate.roots):
            raise ValueError("at least one active root must remain")

    def audit_chain_valid(self) -> bool:
        with self._lock:
            rows = self._db.execute("SELECT sequence,version,digest,previous_hash,event_hash FROM provider_signing_root_audit ORDER BY sequence").fetchall()
        previous = "0" * 64
        for expected, (seq, version, digest, prior, event_hash) in enumerate(rows, 1):
            calculated = hashlib.sha256(
                f"OMEGAPLUS-ROOT-AUDIT-V1|{seq}|{version}|{digest}|{prior}".encode()
            ).hexdigest()
            if seq != expected or prior != previous or calculated != event_hash:
                return False
            previous = event_hash
        return True

    def close(self):
        with self._lock:
            self._db.close()
