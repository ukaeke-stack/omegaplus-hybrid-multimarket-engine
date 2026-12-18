"""SQLite persistence for immutable trust snapshots and verification audit events."""
from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

from .evidence_auth import TrustedSigningKey, VerificationAudit


def _utc_text(value: datetime) -> str:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timestamp must be timezone-aware")
    return value.astimezone(timezone.utc).isoformat(timespec="microseconds")


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


class SQLiteEvidenceStore:
    """Append-only SQLite store for public trust keys and hash-chained audit events."""

    def __init__(self, database: str | Path) -> None:
        self.database = str(database)
        self._initialize()

    def _connect(self):
        db = sqlite3.connect(self.database, timeout=15)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        return db

    def _initialize(self) -> None:
        with self._connect() as db:
            db.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS trust_registry_versions(
                version TEXT PRIMARY KEY, created_at_utc TEXT NOT NULL,
                supersedes TEXT, snapshot_sha256 TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS trusted_signing_keys(
                registry_version TEXT NOT NULL REFERENCES trust_registry_versions(version),
                provider_id TEXT NOT NULL, key_id TEXT NOT NULL, public_key_b64 TEXT NOT NULL,
                valid_from_utc TEXT NOT NULL, valid_until_utc TEXT NOT NULL,
                revoked_at_utc TEXT, provenance TEXT NOT NULL,
                allowed_signature_scopes_json TEXT NOT NULL,
                PRIMARY KEY(registry_version,provider_id,key_id)
            );
            CREATE TABLE IF NOT EXISTS verification_audit(
                sequence INTEGER PRIMARY KEY AUTOINCREMENT, evidence_id TEXT NOT NULL,
                provider_id TEXT NOT NULL, payload_sha256 TEXT NOT NULL, key_id TEXT NOT NULL,
                policy_version TEXT NOT NULL, verifier_version TEXT NOT NULL,
                trust_registry_version TEXT NOT NULL REFERENCES trust_registry_versions(version),
                decided_at_utc TEXT NOT NULL, status TEXT NOT NULL, reason_code TEXT NOT NULL,
                previous_hash TEXT NOT NULL, event_hash TEXT NOT NULL UNIQUE
            );
            CREATE TRIGGER IF NOT EXISTS trust_versions_no_update
            BEFORE UPDATE ON trust_registry_versions BEGIN
                SELECT RAISE(ABORT,'trust registry versions are immutable');
            END;
            CREATE TRIGGER IF NOT EXISTS trust_versions_no_delete
            BEFORE DELETE ON trust_registry_versions BEGIN
                SELECT RAISE(ABORT,'trust registry versions are immutable');
            END;
            CREATE TRIGGER IF NOT EXISTS trusted_keys_no_update
            BEFORE UPDATE ON trusted_signing_keys BEGIN
                SELECT RAISE(ABORT,'trusted signing keys are immutable');
            END;
            CREATE TRIGGER IF NOT EXISTS trusted_keys_no_delete
            BEFORE DELETE ON trusted_signing_keys BEGIN
                SELECT RAISE(ABORT,'trusted signing keys are immutable');
            END;
            CREATE TRIGGER IF NOT EXISTS audit_no_update
            BEFORE UPDATE ON verification_audit BEGIN
                SELECT RAISE(ABORT,'verification audit is append-only');
            END;
            CREATE TRIGGER IF NOT EXISTS audit_no_delete
            BEFORE DELETE ON verification_audit BEGIN
                SELECT RAISE(ABORT,'verification audit is append-only');
            END;
            """)

    def save_trust_registry(
        self, version: str, keys: Iterable[TrustedSigningKey], *,
        created_at_utc: datetime, supersedes: str | None = None,
    ) -> str:
        if not version.strip():
            raise ValueError("registry version must be non-empty")
        material = list(keys)
        identities = [(key.provider_id, key.key_id) for key in material]
        if len(set(identities)) != len(identities):
            raise ValueError("duplicate provider/key identifier in registry snapshot")
        rows = [{
            "provider_id": key.provider_id, "key_id": key.key_id,
            "public_key_b64": key.public_key_b64,
            "valid_from_utc": _utc_text(key.valid_from_utc),
            "valid_until_utc": _utc_text(key.valid_until_utc),
            "revoked_at_utc": _utc_text(key.revoked_at_utc) if key.revoked_at_utc else None,
            "provenance": key.provenance,
            "allowed_signature_scopes": list(key.allowed_signature_scopes),
        } for key in sorted(material, key=lambda item: (item.provider_id, item.key_id))]
        snapshot_hash = hashlib.sha256(_canonical(rows).encode("utf-8")).hexdigest()
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if supersedes is not None and db.execute(
                "SELECT 1 FROM trust_registry_versions WHERE version=?", (supersedes,)
            ).fetchone() is None:
                raise ValueError("superseded registry version does not exist")
            db.execute(
                "INSERT INTO trust_registry_versions VALUES(?,?,?,?)",
                (version, _utc_text(created_at_utc), supersedes, snapshot_hash),
            )
            db.executemany(
                "INSERT INTO trusted_signing_keys VALUES(?,?,?,?,?,?,?,?,?)",
                [(version, row["provider_id"], row["key_id"], row["public_key_b64"],
                  row["valid_from_utc"], row["valid_until_utc"], row["revoked_at_utc"],
                  row["provenance"], _canonical(row["allowed_signature_scopes"])) for row in rows],
            )
        return snapshot_hash

    def load_trust_registry(self, version: str) -> tuple[TrustedSigningKey, ...]:
        with self._connect() as db:
            registry = db.execute(
                "SELECT snapshot_sha256 FROM trust_registry_versions WHERE version=?", (version,)
            ).fetchone()
            if registry is None:
                raise KeyError(version)
            rows = db.execute(
                "SELECT * FROM trusted_signing_keys WHERE registry_version=? ORDER BY provider_id,key_id",
                (version,),
            ).fetchall()
        keys = tuple(TrustedSigningKey(
            provider_id=row["provider_id"], key_id=row["key_id"],
            public_key_b64=row["public_key_b64"],
            valid_from_utc=datetime.fromisoformat(row["valid_from_utc"]),
            valid_until_utc=datetime.fromisoformat(row["valid_until_utc"]),
            revoked_at_utc=datetime.fromisoformat(row["revoked_at_utc"]) if row["revoked_at_utc"] else None,
            provenance=row["provenance"],
            allowed_signature_scopes=tuple(json.loads(row["allowed_signature_scopes_json"])),
        ) for row in rows)
        snapshot = [{
            "provider_id": key.provider_id, "key_id": key.key_id,
            "public_key_b64": key.public_key_b64,
            "valid_from_utc": _utc_text(key.valid_from_utc),
            "valid_until_utc": _utc_text(key.valid_until_utc),
            "revoked_at_utc": _utc_text(key.revoked_at_utc) if key.revoked_at_utc else None,
            "provenance": key.provenance,
            "allowed_signature_scopes": list(key.allowed_signature_scopes),
        } for key in keys]
        actual_hash = hashlib.sha256(_canonical(snapshot).encode("utf-8")).hexdigest()
        if actual_hash != registry["snapshot_sha256"]:
            raise ValueError("trust registry snapshot integrity check failed")
        return keys

    def list_trust_registry_versions(self) -> tuple[dict[str, object], ...]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT version,created_at_utc,supersedes,snapshot_sha256 "
                "FROM trust_registry_versions ORDER BY created_at_utc,version"
            ).fetchall()
        return tuple(dict(row) for row in rows)

    def append_audit(self, event: VerificationAudit, *, trust_registry_version: str) -> None:
        payload = {
            "evidence_id": event.evidence_id, "provider_id": event.provider_id,
            "payload_sha256": event.payload_sha256, "key_id": event.key_id,
            "policy_version": event.policy_version, "verifier_version": event.verifier_version,
            "trust_registry_version": trust_registry_version,
            "decided_at_utc": _utc_text(event.decided_at_utc),
            "status": event.status.value, "reason_code": event.reason_code,
        }
        encoded = _canonical(payload)
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            prior = db.execute(
                "SELECT event_hash FROM verification_audit ORDER BY sequence DESC LIMIT 1"
            ).fetchone()
            previous_hash = prior["event_hash"] if prior else "GENESIS"
            event_hash = hashlib.sha256(
                (previous_hash + "\\n" + encoded).encode("utf-8")
            ).hexdigest()
            db.execute(
                "INSERT INTO verification_audit(evidence_id,provider_id,payload_sha256,key_id,"
                "policy_version,verifier_version,trust_registry_version,decided_at_utc,status,"
                "reason_code,previous_hash,event_hash) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (event.evidence_id, event.provider_id, event.payload_sha256, event.key_id,
                 event.policy_version, event.verifier_version, trust_registry_version,
                 payload["decided_at_utc"], event.status.value, event.reason_code,
                 previous_hash, event_hash),
            )

    def list_audit_events(self) -> tuple[dict[str, object], ...]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT * FROM verification_audit ORDER BY sequence"
            ).fetchall()
        return tuple(dict(row) for row in rows)

    def verify_audit_chain(self) -> bool:
        previous_hash = "GENESIS"
        for row in self.list_audit_events():
            payload = {key: row[key] for key in (
                "evidence_id", "provider_id", "payload_sha256", "key_id",
                "policy_version", "verifier_version", "trust_registry_version",
                "decided_at_utc", "status", "reason_code",
            )}
            expected = hashlib.sha256(
                (previous_hash + "\\n" + _canonical(payload)).encode("utf-8")
            ).hexdigest()
            if row["previous_hash"] != previous_hash or row["event_hash"] != expected:
                return False
            previous_hash = row["event_hash"]
        return True
