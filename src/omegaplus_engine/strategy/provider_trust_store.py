"""Versioned, fail-closed provider public-key trust configuration.

The loader accepts bytes from a caller-controlled trusted configuration source.
It never fetches network resources or reads ambient environment variables.
"""
from __future__ import annotations

import base64
import binascii
import json
import hashlib
import sqlite3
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

    def __init__(
        self, initial: ProviderTrustStoreSnapshot, *, database: str | None = None
    ) -> None:
        if not isinstance(initial, ProviderTrustStoreSnapshot):
            raise TypeError("initial snapshot is required")
        self._validate(initial)
        if database is not None and (not isinstance(database, str) or not database.strip()):
            raise ValueError("database must be a non-empty path")
        self._lock = threading.RLock()
        self._db = None
        self._snapshot = initial
        if database is not None:
            self._db = sqlite3.connect(database, timeout=10.0, check_same_thread=False)
            if database != ":memory:":
                self._db.execute("PRAGMA journal_mode=WAL")
                self._db.execute("PRAGMA synchronous=FULL")
            self._db.executescript("""
                CREATE TABLE IF NOT EXISTS provider_trust_state (
                    singleton INTEGER PRIMARY KEY CHECK(singleton=1),
                    store_id TEXT NOT NULL,
                    version INTEGER NOT NULL,
                    bundle BLOB NOT NULL
                );
                CREATE TABLE IF NOT EXISTS provider_trust_audit (
                    sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_type TEXT NOT NULL,
                    store_id TEXT NOT NULL,
                    version INTEGER NOT NULL,
                    payload_digest TEXT NOT NULL,
                    previous_hash TEXT NOT NULL,
                    event_hash TEXT NOT NULL UNIQUE
                );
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
            row = self._db.execute(
                "SELECT store_id, version, bundle FROM provider_trust_state WHERE singleton=1"
            ).fetchone()
            if row is None:
                self._db.execute(
                    "INSERT INTO provider_trust_state(singleton,store_id,version,bundle) VALUES(1,?,?,?)",
                    (initial.store_id, initial.version, self._encode(initial)),
                )
                self._db.commit()
            else:
                persisted = parse_provider_trust_bundle(row[2])
                if persisted.store_id != initial.store_id:
                    raise ValueError("persisted trust store identity mismatch")
                if initial.version < persisted.version:
                    raise ValueError("initial trust store version is older than durable state")
                if initial.version > persisted.version:
                    self.replace(initial)
                self._snapshot = self._read_persisted()

    @staticmethod
    def _validate(snapshot: ProviderTrustStoreSnapshot) -> None:
        if not isinstance(snapshot.store_id, str) or not snapshot.store_id.strip():
            raise ValueError("incomplete trust store identity")
        if type(snapshot.version) is not int or snapshot.version < 1 or not snapshot.keys:
            raise ValueError("incomplete trust store snapshot")
        ids = [key.key_id for key in snapshot.keys]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate trusted key id")

    @staticmethod
    def _encode(snapshot: ProviderTrustStoreSnapshot) -> bytes:
        document = {
            "schema_version": 1, "store_id": snapshot.store_id,
            "version": snapshot.version,
            "keys": [{
                "key_id": key.key_id, "provider_id": key.provider_id,
                "public_key_b64": base64.b64encode(key.public_key).decode("ascii"),
                "revoked": key.revoked,
            } for key in snapshot.keys],
        }
        return json.dumps(document, sort_keys=True, separators=(",", ":")).encode("utf-8")

    def _read_persisted(self) -> ProviderTrustStoreSnapshot:
        if self._db is None:
            return self._snapshot
        row = self._db.execute(
            "SELECT bundle FROM provider_trust_state WHERE singleton=1"
        ).fetchone()
        if row is None:
            raise RuntimeError("durable trust state is missing")
        snapshot = parse_provider_trust_bundle(row[0])
        self._validate(snapshot)
        return snapshot

    def snapshot(self) -> ProviderTrustStoreSnapshot:
        with self._lock:
            return self._read_persisted()

    @staticmethod
    def _audit_hash(sequence: int, event_type: str, store_id: str, version: int,
                    payload_digest: str, previous_hash: str) -> str:
        canonical = json.dumps({
            "sequence": sequence, "event_type": event_type, "store_id": store_id,
            "version": version, "payload_digest": payload_digest,
            "previous_hash": previous_hash,
        }, sort_keys=True, separators=(",", ":")).encode("utf-8")
        return hashlib.sha256(b"OMEGAPLUS-TRUST-AUDIT-V1\\x00" + canonical).hexdigest()

    def _append_audit_payload_in_transaction(self, event_type: str, store_id: str,
                                             version: int, payload: bytes) -> None:
        if self._db is None:
            return
        digest = hashlib.sha256(payload).hexdigest()
        row = self._db.execute(
            "SELECT sequence,event_hash FROM provider_trust_audit ORDER BY sequence DESC LIMIT 1"
        ).fetchone()
        previous = row[1] if row else "0" * 64
        sequence = row[0] + 1 if row else 1
        event_hash = self._audit_hash(
            sequence, event_type, store_id, version, digest, previous
        )
        self._db.execute(
            """INSERT INTO provider_trust_audit
            (sequence,event_type,store_id,version,payload_digest,previous_hash,event_hash)
            VALUES(?,?,?,?,?,?,?)""",
            (sequence, event_type, store_id, version, digest, previous, event_hash),
        )

    def _append_audit_in_transaction(self, event_type: str,
                                     snapshot: ProviderTrustStoreSnapshot,
                                     payload: bytes | None = None) -> None:
        self._append_audit_payload_in_transaction(
            event_type, snapshot.store_id, snapshot.version,
            payload if payload is not None else self._encode(snapshot),
        )

    def _record_rejected_signed_payload(self, raw: bytes, expected_store_id: str) -> None:
        if self._db is None:
            raise RuntimeError("signed trust updates require durable SQLite audit")
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                current = self._read_persisted()
                self._append_audit_payload_in_transaction(
                    "rejected", expected_store_id, current.version, raw
                )
                self._db.commit()
            except Exception:
                if self._db.in_transaction:
                    self._db.rollback()
                raise

    def replace_signed(self, raw: bytes, *, trusted_signing_keys: dict[str, bytes],
                       expected_store_id: str) -> None:
        """Verify signed provenance, then atomically update trust state and audit exact wrapper bytes."""
        if not isinstance(raw, bytes) or not raw:
            raise ValueError("signed trust bundle must be non-empty bytes")
        if not isinstance(expected_store_id, str) or not expected_store_id.strip():
            raise ValueError("expected_store_id is required")
        if self._db is None:
            raise RuntimeError("signed trust updates require durable SQLite audit")
        from .provider_trust_provenance import verify_signed_provider_trust_bundle
        try:
            candidate = verify_signed_provider_trust_bundle(
                raw, trusted_signing_keys=trusted_signing_keys
            )
            if candidate.store_id != expected_store_id:
                raise ValueError("signed trust bundle store identity mismatch")
        except Exception:
            self._record_rejected_signed_payload(raw, expected_store_id)
            raise
        self._replace(candidate, audit_payload=raw)

    def replace_signed_managed(self, raw: bytes, *, signing_root_manager,
                               expected_store_id: str, expected_signing_root_store_id: str,
                               now=None) -> None:
        """Verify against a pinned durable root store before atomically updating trust."""
        if not isinstance(raw, bytes) or not raw:
            raise ValueError("signed trust bundle must be non-empty bytes")
        if not isinstance(expected_store_id, str) or not expected_store_id.strip():
            raise ValueError("expected_store_id is required")
        if (not isinstance(expected_signing_root_store_id, str)
                or not expected_signing_root_store_id.strip()):
            raise ValueError("expected_signing_root_store_id is required")
        if self._db is None:
            raise RuntimeError("signed trust updates require durable SQLite audit")
        if not callable(getattr(signing_root_manager, "resolve", None)):
            raise TypeError("managed signing-root manager is required")
        lease = getattr(signing_root_manager, "verification_lease", None)
        snapshot_reader = getattr(signing_root_manager, "snapshot", None)
        if not callable(lease) or not callable(snapshot_reader):
            raise TypeError("managed signing-root manager must provide verification_lease() and snapshot()")
        from .provider_trust_provenance import verify_signed_provider_trust_bundle
        # Pin root authority identity as well as holding it stable until commit.
        with lease():
            try:
                root_snapshot = snapshot_reader()
                if root_snapshot.store_id != expected_signing_root_store_id:
                    raise ValueError("managed signing-root store identity mismatch")
                candidate = verify_signed_provider_trust_bundle(
                    raw, signing_root_manager=signing_root_manager, now=now
                )
                if candidate.store_id != expected_store_id:
                    raise ValueError("signed trust bundle store identity mismatch")
            except Exception:
                self._record_rejected_signed_payload(raw, expected_store_id)
                raise
            self._replace(candidate, audit_payload=raw)

    def audit_chain_valid(self) -> bool:
        if self._db is None:
            raise RuntimeError("durable audit requires a configured database")
        with self._lock:
            rows = self._db.execute(
                """SELECT sequence,event_type,store_id,version,payload_digest,previous_hash,event_hash
                FROM provider_trust_audit ORDER BY sequence"""
            ).fetchall()
        previous = "0" * 64
        for expected, row in enumerate(rows, start=1):
            sequence, event_type, store_id, version, digest, prior, event_hash = row
            if sequence != expected or prior != previous:
                return False
            if self._audit_hash(sequence, event_type, store_id, version, digest, prior) != event_hash:
                return False
            previous = event_hash
        return True

    def audit_events(self) -> tuple[tuple, ...]:
        if self._db is None:
            raise RuntimeError("durable audit requires a configured database")
        with self._lock:
            return tuple(self._db.execute(
                """SELECT sequence,event_type,store_id,version,payload_digest,previous_hash,event_hash
                FROM provider_trust_audit ORDER BY sequence"""
            ).fetchall())

    def replace(self, candidate: ProviderTrustStoreSnapshot) -> None:
        """Atomically persist a caller-verified snapshot and its audit event."""
        self._replace(candidate)

    def _replace(self, candidate: ProviderTrustStoreSnapshot,
                 *, audit_payload: bytes | None = None) -> None:
        if not isinstance(candidate, ProviderTrustStoreSnapshot):
            raise TypeError("candidate snapshot is required")
        self._validate(candidate)
        with self._lock:
            if self._db is not None:
                self._db.execute("BEGIN IMMEDIATE")
                try:
                    current = self._read_persisted()
                    try:
                        self._validate_transition(current, candidate)
                    except Exception:
                        self._append_audit_in_transaction("rejected", candidate, audit_payload)
                        self._db.commit()
                        raise
                    self._db.execute(
                        "UPDATE provider_trust_state SET store_id=?, version=?, bundle=? WHERE singleton=1",
                        (candidate.store_id, candidate.version, self._encode(candidate)),
                    )
                    self._append_audit_in_transaction("accepted", candidate, audit_payload)
                    self._db.commit()
                except Exception:
                    if self._db.in_transaction:
                        self._db.rollback()
                    raise
                self._snapshot = candidate
                return
            self._validate_transition(self._snapshot, candidate)
            self._snapshot = candidate

    @staticmethod
    def _validate_transition(current: ProviderTrustStoreSnapshot,
                             candidate: ProviderTrustStoreSnapshot) -> None:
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

    def close(self) -> None:
        with self._lock:
            if self._db is not None:
                self._db.close()
                self._db = None
