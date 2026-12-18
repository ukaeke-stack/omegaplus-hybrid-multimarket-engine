"""Purpose-separated, replay-resistant signed deployment authorization.

Authorization envelopes are issued by a separately governed deployment-policy
authority. This module only verifies them; it does not mint authorizations or
hold private signing keys. Use a dedicated trust-root store and durable replay DB.
"""
from __future__ import annotations

import base64
import binascii
from datetime import datetime, timezone
import hashlib
import json
import sqlite3

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from .provider_signing_roots import ProviderSigningRootManager

DEPLOYMENT_AUTHORIZATION_PURPOSE = "deployment_authorization"
_DOMAIN = b"OMEGAPLUS-DEPLOYMENT-AUTHORIZATION-V1\\x00"
_ENVELOPE_FIELDS = {"schema_version", "purpose", "key_id", "payload_b64", "signature_b64"}
_PAYLOAD_FIELDS = {
    "schema_version", "authorization_id", "market_id", "artifact_digest",
    "release_id", "issued_at", "expires_at", "nonce",
}


def _canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False).encode("utf-8")


def _decode(value: object, field: str) -> bytes:
    if not isinstance(value, str) or not value:
        raise ValueError(f"{field} must be non-empty base64")
    try:
        decoded = base64.b64decode(value, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ValueError(f"{field} is invalid base64") from exc
    if base64.b64encode(decoded).decode("ascii") != value:
        raise ValueError(f"{field} is not canonical base64")
    return decoded


def _timestamp(value: object, field: str) -> datetime:
    if not isinstance(value, str):
        raise ValueError(f"{field} must be an ISO-8601 string")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field} is invalid") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must include a UTC offset")
    return parsed.astimezone(timezone.utc)


class ManagedDeploymentAuthorizationVerifier:
    """Verify exact-scope authorization against a dedicated managed root store."""

    def __init__(self, *, signing_roots: ProviderSigningRootManager,
                 expected_store_id: str, replay_database: str):
        if not isinstance(signing_roots, ProviderSigningRootManager):
            raise TypeError("managed deployment-authorization root manager is required")
        if not isinstance(expected_store_id, str) or not expected_store_id.strip():
            raise ValueError("expected_store_id is required")
        if not isinstance(replay_database, str) or not replay_database.strip():
            raise ValueError("durable replay database path is required")
        if signing_roots.snapshot().store_id != expected_store_id:
            raise ValueError("deployment-authorization trust-store identity mismatch")
        self._roots = signing_roots
        self._store_id = expected_store_id
        self._db = sqlite3.connect(replay_database, timeout=10.0)
        if replay_database != ":memory:":
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.execute("PRAGMA synchronous=FULL")
        self._db.execute("""CREATE TABLE IF NOT EXISTS consumed_deployment_authorizations (
            authorization_id TEXT PRIMARY KEY, nonce_hash TEXT NOT NULL UNIQUE,
            market_id TEXT NOT NULL, artifact_digest TEXT NOT NULL,
            release_id TEXT NOT NULL, consumed_at TEXT NOT NULL)""")
        self._db.executescript("""
            CREATE TRIGGER IF NOT EXISTS deployment_authorizations_no_update
            BEFORE UPDATE ON consumed_deployment_authorizations BEGIN
                SELECT RAISE(ABORT, 'authorization replay ledger is append-only');
            END;
            CREATE TRIGGER IF NOT EXISTS deployment_authorizations_no_delete
            BEFORE DELETE ON consumed_deployment_authorizations BEGIN
                SELECT RAISE(ABORT, 'authorization replay ledger is append-only');
            END;
        """)
        self._db.commit()

    def verify_and_consume(self, envelope_bytes: bytes, *, expected_market_id: str,
                           expected_artifact_digest: str, expected_release_id: str,
                           now: datetime | None = None) -> dict[str, str]:
        if not isinstance(envelope_bytes, bytes) or not envelope_bytes or len(envelope_bytes) > 64_000:
            raise ValueError("authorization envelope must be non-empty bytes no larger than 64 KB")
        for value, name in ((expected_market_id, "market_id"),
                            (expected_artifact_digest, "artifact_digest"),
                            (expected_release_id, "release_id")):
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"expected {name} is required")
        instant = now or datetime.now(timezone.utc)
        if instant.tzinfo is None or instant.utcoffset() is None:
            raise ValueError("now must be timezone-aware")
        try:
            envelope = json.loads(envelope_bytes.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("authorization envelope is invalid JSON") from exc
        if not isinstance(envelope, dict) or set(envelope) != _ENVELOPE_FIELDS:
            raise ValueError("authorization envelope has unknown or missing fields")
        if type(envelope["schema_version"]) is not int or envelope["schema_version"] != 1:
            raise ValueError("unsupported authorization envelope version")
        if envelope["purpose"] != DEPLOYMENT_AUTHORIZATION_PURPOSE:
            raise ValueError("authorization purpose mismatch")
        key_id = envelope["key_id"]
        if not isinstance(key_id, str) or not key_id.strip():
            raise ValueError("authorization key_id is required")
        payload_bytes = _decode(envelope["payload_b64"], "payload_b64")
        signature = _decode(envelope["signature_b64"], "signature_b64")
        if len(signature) != 64:
            raise ValueError("Ed25519 signature must be 64 bytes")
        try:
            payload = json.loads(payload_bytes.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("authorization payload is invalid JSON") from exc
        if not isinstance(payload, dict) or set(payload) != _PAYLOAD_FIELDS:
            raise ValueError("authorization payload has unknown or missing fields")
        if type(payload["schema_version"]) is not int or payload["schema_version"] != 1:
            raise ValueError("unsupported authorization payload version")
        if _canonical(payload) != payload_bytes:
            raise ValueError("authorization payload is not canonical JSON")
        if (payload["market_id"], payload["artifact_digest"], payload["release_id"]) != (
            expected_market_id, expected_artifact_digest, expected_release_id
        ):
            raise ValueError("deployment authorization scope mismatch")
        for field in ("authorization_id", "nonce"):
            if not isinstance(payload[field], str) or not payload[field].strip():
                raise ValueError(f"{field} is required")
        issued = _timestamp(payload["issued_at"], "issued_at")
        expires = _timestamp(payload["expires_at"], "expires_at")
        current = instant.astimezone(timezone.utc)
        if expires <= issued or (expires - issued).total_seconds() > 900:
            raise ValueError("authorization validity window is invalid or exceeds 15 minutes")
        if current < issued or current >= expires:
            raise ValueError("deployment authorization is expired or future-dated")

        # Root state remains locked while signature verification and nonce
        # consumption are performed, so revocation cannot race this decision.
        with self._roots.verification_lease():
            snapshot = self._roots.snapshot()
            if snapshot.store_id != self._store_id:
                raise ValueError("deployment-authorization trust-store identity changed")
            public = self._roots.resolve(key_id, now=current)
            try:
                Ed25519PublicKey.from_public_bytes(public).verify(
                    signature, _DOMAIN + payload_bytes
                )
            except (InvalidSignature, ValueError) as exc:
                raise ValueError("deployment authorization signature rejected") from exc
            nonce_hash = hashlib.sha256(payload["nonce"].encode("utf-8")).hexdigest()
            try:
                self._db.execute("BEGIN IMMEDIATE")
                self._db.execute(
                    """INSERT INTO consumed_deployment_authorizations
                    (authorization_id,nonce_hash,market_id,artifact_digest,release_id,consumed_at)
                    VALUES(?,?,?,?,?,?)""",
                    (payload["authorization_id"], nonce_hash, expected_market_id,
                     expected_artifact_digest, expected_release_id, current.isoformat()),
                )
                self._db.commit()
            except sqlite3.IntegrityError as exc:
                self._db.rollback()
                raise ValueError("deployment authorization replay detected") from exc
            except Exception:
                self._db.rollback()
                raise
        return {
            "authorization_id": payload["authorization_id"],
            "market_id": expected_market_id,
            "artifact_digest": expected_artifact_digest,
            "release_id": expected_release_id,
        }

    def close(self) -> None:
        self._db.close()


def encode_signed_deployment_authorization(payload: dict[str, object], *,
                                           key_id: str, signer) -> bytes:
    """Issuer-side helper; signer must be an externally held Ed25519 private key."""
    if not isinstance(payload, dict) or set(payload) != _PAYLOAD_FIELDS:
        raise ValueError("authorization payload has unknown or missing fields")
    if payload.get("schema_version") != 1 or type(payload.get("schema_version")) is not int:
        raise ValueError("unsupported authorization payload version")
    if not isinstance(key_id, str) or not key_id.strip():
        raise ValueError("key_id is required")
    body = _canonical(payload)
    signature = signer.sign(_DOMAIN + body)
    return _canonical({
        "schema_version": 1, "purpose": DEPLOYMENT_AUTHORIZATION_PURPOSE,
        "key_id": key_id, "payload_b64": base64.b64encode(body).decode("ascii"),
        "signature_b64": base64.b64encode(signature).decode("ascii"),
    })
