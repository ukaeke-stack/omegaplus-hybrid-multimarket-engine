"""Immutable content-addressed model artifact registry.

The initial signer uses HMAC-SHA256 with an externally supplied shared secret.
That is suitable for controlled integration tests, not a substitute for
production asymmetric signing or managed key custody.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import hmac
import json
import sqlite3
from typing import Mapping


@dataclass(frozen=True)
class ArtifactManifest:
    market_id: str
    artifact_digest: str
    model_version: str
    dataset_lineage: tuple[str, ...]
    evaluation_policy_version: str
    evidence_refs: tuple[str, ...]
    signature_algorithm: str
    signer_key_id: str
    created_at: str


def _canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False).encode("utf-8")


def _required_text(value: str, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be non-empty")
    return value.strip()


class SQLiteArtifactRegistry:
    """Store immutable artifact bytes and signed manifests in SQLite."""

    def __init__(self, database: str = ":memory:") -> None:
        if not isinstance(database, str) or not database.strip():
            raise ValueError("database must be a non-empty path")
        self._db = sqlite3.connect(database)
        self._db.row_factory = sqlite3.Row
        if database != ":memory:":
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.execute("PRAGMA synchronous=FULL")
        self._db.executescript("""
        CREATE TABLE IF NOT EXISTS model_artifacts (
            digest TEXT PRIMARY KEY,
            artifact BLOB NOT NULL,
            market_id TEXT NOT NULL,
            manifest_json TEXT NOT NULL,
            signature TEXT NOT NULL,
            registered_at TEXT NOT NULL
        );
        CREATE TRIGGER IF NOT EXISTS model_artifacts_no_update
        BEFORE UPDATE ON model_artifacts BEGIN
            SELECT RAISE(ABORT, 'artifact registry is immutable');
        END;
        CREATE TRIGGER IF NOT EXISTS model_artifacts_no_delete
        BEFORE DELETE ON model_artifacts BEGIN
            SELECT RAISE(ABORT, 'artifact registry is append-only');
        END;
        """)
        self._db.commit()

    def register(
        self, artifact: bytes, *, market_id: str, model_version: str,
        dataset_lineage: tuple[str, ...], evaluation_policy_version: str,
        evidence_refs: tuple[str, ...], signer_key_id: str, signing_key: bytes,
        created_at: datetime | None = None,
    ) -> ArtifactManifest:
        if not isinstance(artifact, bytes) or not artifact:
            raise ValueError("artifact must be non-empty bytes")
        market = _required_text(market_id, "market_id")
        version = _required_text(model_version, "model_version")
        policy = _required_text(evaluation_policy_version, "evaluation_policy_version")
        key_id = _required_text(signer_key_id, "signer_key_id")
        if not isinstance(signing_key, bytes) or len(signing_key) < 32:
            raise ValueError("signing_key must contain at least 32 bytes")
        if not isinstance(dataset_lineage, tuple) or not dataset_lineage or any(
            not isinstance(item, str) or not item.strip() for item in dataset_lineage
        ):
            raise ValueError("dataset_lineage must be a non-empty tuple of identifiers")
        if not isinstance(evidence_refs, tuple) or not evidence_refs or any(
            not isinstance(item, str) or not item.strip() for item in evidence_refs
        ):
            raise ValueError("evidence_refs must be a non-empty tuple of identifiers")
        instant = created_at or datetime.now(timezone.utc)
        if instant.tzinfo is None:
            raise ValueError("created_at must be timezone-aware")
        digest = hashlib.sha256(artifact).hexdigest()
        payload = {
            "market_id": market, "artifact_digest": digest, "model_version": version,
            "dataset_lineage": list(dataset_lineage),
            "evaluation_policy_version": policy, "evidence_refs": list(evidence_refs),
            "signature_algorithm": "HMAC-SHA256", "signer_key_id": key_id,
            "created_at": instant.astimezone(timezone.utc).isoformat(),
        }
        signature = hmac.new(signing_key, _canonical(payload), hashlib.sha256).hexdigest()
        manifest_json = _canonical(payload).decode("utf-8")
        try:
            self._db.execute(
                "INSERT INTO model_artifacts(digest,artifact,market_id,manifest_json,signature,registered_at) "
                "VALUES(?,?,?,?,?,?)",
                (digest, sqlite3.Binary(artifact), market, manifest_json, signature,
                 datetime.now(timezone.utc).isoformat()),
            )
            self._db.commit()
        except sqlite3.IntegrityError as exc:
            self._db.rollback()
            raise ValueError("artifact digest is already registered; registry entries cannot be rebound") from exc
        return ArtifactManifest(
            market, digest, version, dataset_lineage, policy, evidence_refs,
            "HMAC-SHA256", key_id, payload["created_at"],
        )

    def verify(self, digest: str, *, market_id: str,
               verification_keys: Mapping[str, bytes]) -> dict[str, object]:
        row = self._db.execute(
            "SELECT * FROM model_artifacts WHERE digest=?", (digest,)
        ).fetchone()
        if row is None:
            return {"valid": False, "reason": "artifact_not_found"}
        if row["market_id"] != market_id:
            return {"valid": False, "reason": "market_mismatch"}
        artifact = bytes(row["artifact"])
        actual_digest = hashlib.sha256(artifact).hexdigest()
        if not hmac.compare_digest(actual_digest, row["digest"]):
            return {"valid": False, "reason": "artifact_digest_mismatch"}
        try:
            payload = json.loads(row["manifest_json"])
            key_id = payload["signer_key_id"]
            key = verification_keys.get(key_id)
        except (ValueError, KeyError, TypeError):
            return {"valid": False, "reason": "manifest_invalid"}
        if not isinstance(key, bytes) or len(key) < 32:
            return {"valid": False, "reason": "verification_key_unavailable"}
        if payload.get("market_id") != market_id or payload.get("artifact_digest") != actual_digest:
            return {"valid": False, "reason": "manifest_binding_mismatch"}
        if payload.get("signature_algorithm") != "HMAC-SHA256":
            return {"valid": False, "reason": "unsupported_signature_algorithm"}
        expected = hmac.new(key, _canonical(payload), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, row["signature"]):
            return {"valid": False, "reason": "signature_invalid"}
        return {"valid": True, "reason": "verified", "market_id": market_id,
                "artifact_digest": actual_digest, "signer_key_id": key_id,
                "model_version": payload.get("model_version")}

    def get_verified_artifact(
        self, digest: str, *, market_id: str,
        verification_keys: Mapping[str, bytes],
    ) -> bytes:
        """Return artifact bytes only after digest, market, and signature verification."""
        result = self.verify(
            digest, market_id=market_id, verification_keys=verification_keys
        )
        if result["valid"] is not True:
            raise ValueError(f"artifact verification failed: {result['reason']}")
        row = self._db.execute(
            "SELECT artifact FROM model_artifacts WHERE digest=? AND market_id=?",
            (digest, market_id),
        ).fetchone()
        if row is None:
            raise ValueError("verified artifact disappeared from registry")
        artifact = bytes(row["artifact"])
        if hashlib.sha256(artifact).hexdigest() != digest:
            raise ValueError("artifact digest changed after verification")
        return artifact

    def verified_rollback_plan(
        self, *, target_digest: str, market_id: str,
        verification_keys: Mapping[str, bytes], current_release_id: str,
        target_release_id: str, authorized: bool,
    ) -> dict[str, object]:
        if authorized is not True:
            return {"decision": "blocked", "reason": "rollback_authorization_missing"}
        verification = self.verify(
            target_digest, market_id=market_id, verification_keys=verification_keys
        )
        if verification["valid"] is not True:
            return {"decision": "blocked", "reason": verification["reason"]}
        if not _required_text(current_release_id, "current_release_id") or not _required_text(
            target_release_id, "target_release_id"
        ):
            raise ValueError("release identifiers are required")
        if current_release_id == target_release_id:
            return {"decision": "blocked", "reason": "target_is_current_release"}
        return {
            "decision": "rollback_plan_verified_not_executed",
            "market_id": market_id, "target_digest": target_digest,
            "current_release_id": current_release_id,
            "target_release_id": target_release_id,
            "verification": verification,
        }

    def close(self) -> None:
        self._db.close()
