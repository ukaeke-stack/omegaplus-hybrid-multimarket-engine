"""Fail-closed adapter for controlled model release activation.

No concrete production target is configured by this module. The adapter is
disabled by default and requires an injected deployment target plus verified
market-specific evidence and artifact provenance. The target must implement
idempotency-key and compare-and-swap semantics.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
import sqlite3
from typing import Mapping, Protocol

from .artifact_registry import SQLiteArtifactRegistry
from .deployment_release_gate import GatePolicy, ReleaseEvidence, evaluate_release
from .provider_contract import parse_provider_readback


class DeploymentTarget(Protocol):
    """External serving platform contract; implementations own atomic activation."""

    def apply_release(
        self, *, market_id: str, artifact_digest: str, artifact: bytes,
        release_id: str, expected_current_release_id: str | None,
        expected_current_digest: str | None, idempotency_key: str, operation: str,
    ) -> Mapping[str, object]:
        """Apply an activation/rollback atomically or reject the compare-and-swap."""

    def read_release(self, *, market_id: str) -> Mapping[str, object]:
        """Return provider readback: market_id, release_id, artifact_digest."""


class ProviderReadbackVerifier(Protocol):
    """Verify provider identity and authenticity before parsing readback.

    Implementations must verify a signed response or authenticated transport
    peer, bind the verified response to expected_market_id, and reject replayed
    or otherwise untrusted responses. A boolean in the response body is not
    an authentication mechanism.
    """

    def verify(
        self, readback: Mapping[str, object], *, expected_market_id: str,
    ) -> bool:
        """Return True only after cryptographic/transport trust verification."""


class ControlledDeploymentAdapter:
    """Coordinate verified releases without embedding provider credentials."""

    def __init__(
        self, *, registry: SQLiteArtifactRegistry, gate_policy: GatePolicy,
        verification_keys: Mapping[str, bytes], database: str = ":memory:",
        target: DeploymentTarget | None = None, enabled: bool = False,
        readback_verifier: ProviderReadbackVerifier | None = None,
    ) -> None:
        if not isinstance(database, str) or not database.strip():
            raise ValueError("database must be a non-empty path")
        if not isinstance(enabled, bool):
            raise ValueError("enabled must be boolean")
        self.registry = registry
        self.gate_policy = gate_policy
        self.verification_keys = dict(verification_keys)
        self.target = target
        self.enabled = enabled
        self.readback_verifier = readback_verifier
        self._db = sqlite3.connect(database, timeout=5.0)
        self._db.row_factory = sqlite3.Row
        if database != ":memory:":
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.execute("PRAGMA synchronous=FULL")
        self._db.executescript("""
        CREATE TABLE IF NOT EXISTS deployment_market_state (
            market_id TEXT PRIMARY KEY,
            current_release_id TEXT,
            current_digest TEXT,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS deployment_operations (
            idempotency_key TEXT PRIMARY KEY,
            market_id TEXT NOT NULL,
            release_id TEXT NOT NULL,
            artifact_digest TEXT NOT NULL,
            operation TEXT NOT NULL CHECK(operation IN ('deploy','rollback')),
            expected_current_release_id TEXT,
            expected_current_digest TEXT,
            status TEXT NOT NULL CHECK(status IN
                ('pending','succeeded','failed','outcome_unknown')),
            result_json TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TRIGGER IF NOT EXISTS deployment_operations_no_delete
        BEFORE DELETE ON deployment_operations BEGIN
            SELECT RAISE(ABORT, 'deployment operation journal is append-only');
        END;
        CREATE TABLE IF NOT EXISTS deployment_reconciliation_events (
            event_id INTEGER PRIMARY KEY AUTOINCREMENT,
            idempotency_key TEXT NOT NULL,
            market_id TEXT NOT NULL,
            observed_release_id TEXT,
            observed_digest TEXT,
            outcome TEXT NOT NULL,
            observed_at TEXT NOT NULL
        );
        CREATE TRIGGER IF NOT EXISTS deployment_reconciliation_no_update
        BEFORE UPDATE ON deployment_reconciliation_events BEGIN
            SELECT RAISE(ABORT, 'reconciliation events are append-only');
        END;
        CREATE TRIGGER IF NOT EXISTS deployment_reconciliation_no_delete
        BEFORE DELETE ON deployment_reconciliation_events BEGIN
            SELECT RAISE(ABORT, 'reconciliation events are append-only');
        END;
        """)
        columns = {row["name"] for row in self._db.execute(
            "PRAGMA table_info(deployment_operations)"
        ).fetchall()}
        if "expected_current_digest" not in columns:
            self._db.execute(
                "ALTER TABLE deployment_operations ADD COLUMN expected_current_digest TEXT"
            )
        self._db.commit()

    def current_release(self, market_id: str) -> dict[str, object] | None:
        row = self._db.execute(
            "SELECT market_id,current_release_id,current_digest,updated_at "
            "FROM deployment_market_state WHERE market_id=?", (market_id,)
        ).fetchone()
        return dict(row) if row is not None else None

    def _execute(
        self, *, operation: str, market_id: str, artifact_digest: str,
        release_id: str, expected_current_release_id: str | None,
        expected_current_digest: str | None, idempotency_key: str, artifact: bytes,
    ) -> dict[str, object]:
        if self.enabled is not True or self.target is None:
            return {"decision": "blocked", "reason": "deployment_adapter_disabled_or_target_missing"}
        if operation not in {"deploy", "rollback"}:
            raise ValueError("unsupported deployment operation")
        for value, name in ((market_id, "market_id"), (artifact_digest, "artifact_digest"),
                            (release_id, "release_id"), (idempotency_key, "idempotency_key")):
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be non-empty")
        if expected_current_release_id is not None and (
            not isinstance(expected_current_release_id, str) or not expected_current_release_id.strip()
        ):
            raise ValueError("expected_current_release_id must be non-empty or None")
        if expected_current_digest is not None and (
            not isinstance(expected_current_digest, str) or not expected_current_digest.strip()
        ):
            raise ValueError("expected_current_digest must be non-empty or None")
        if (expected_current_release_id is None) != (expected_current_digest is None):
            raise ValueError("expected current release ID and digest must both be set or both be None")
        now = datetime.now(timezone.utc).isoformat()
        self._db.execute("BEGIN IMMEDIATE")
        try:
            prior = self._db.execute(
                "SELECT * FROM deployment_operations WHERE idempotency_key=?",
                (idempotency_key,),
            ).fetchone()
            if prior is not None:
                if (
                    prior["market_id"], prior["release_id"], prior["artifact_digest"],
                    prior["operation"], prior["expected_current_release_id"],
                    prior["expected_current_digest"]
                ) != (
                    market_id, release_id, artifact_digest, operation,
                    expected_current_release_id, expected_current_digest
                ):
                    raise ValueError("idempotency key is already bound to a different operation")
                if prior["status"] == "succeeded":
                    self._db.commit()
                    return {"decision": "already_applied", "release_id": release_id,
                            "idempotency_key": idempotency_key}
                self._db.commit()
                return {"decision": "blocked", "reason": "prior_operation_requires_reconciliation",
                        "status": prior["status"]}
            state = self._db.execute(
                "SELECT current_release_id,current_digest FROM deployment_market_state WHERE market_id=?",
                (market_id,),
            ).fetchone()
            actual_current = state["current_release_id"] if state else None
            actual_digest = state["current_digest"] if state else None
            if (actual_current, actual_digest) != (expected_current_release_id, expected_current_digest):
                raise RuntimeError("deployment compare-and-swap conflict")
            self._db.execute(
                """INSERT INTO deployment_operations
                (idempotency_key,market_id,release_id,artifact_digest,operation,
                 expected_current_release_id,expected_current_digest,status,created_at,updated_at)
                VALUES(?,?,?,?,?,?,?, 'pending',?,?)""",
                (idempotency_key, market_id, release_id, artifact_digest, operation,
                 expected_current_release_id, expected_current_digest, now, now),
            )
            self._db.commit()
        except Exception:
            self._db.rollback()
            raise

        try:
            result = self.target.apply_release(
                market_id=market_id, artifact_digest=artifact_digest, artifact=artifact,
                release_id=release_id, expected_current_release_id=expected_current_release_id,
                expected_current_digest=expected_current_digest,
                idempotency_key=idempotency_key, operation=operation,
            )
            if not isinstance(result, Mapping) or result.get("success") is not True:
                raise RuntimeError("deployment target did not confirm successful activation")
        except Exception as exc:
            self._db.execute(
                "UPDATE deployment_operations SET status='outcome_unknown',result_json=?,updated_at=? "
                "WHERE idempotency_key=? AND status='pending'",
                (json.dumps({"error_type": type(exc).__name__}), datetime.now(timezone.utc).isoformat(),
                 idempotency_key),
            )
            self._db.commit()
            return {"decision": "outcome_unknown_requires_reconciliation",
                    "idempotency_key": idempotency_key}

        completed = datetime.now(timezone.utc).isoformat()
        result_json = json.dumps(dict(result), sort_keys=True, separators=(",", ":"), default=str)
        self._db.execute("BEGIN IMMEDIATE")
        try:
            self._db.execute(
                """INSERT INTO deployment_market_state
                (market_id,current_release_id,current_digest,updated_at) VALUES(?,?,?,?)
                ON CONFLICT(market_id) DO UPDATE SET current_release_id=excluded.current_release_id,
                current_digest=excluded.current_digest,updated_at=excluded.updated_at""",
                (market_id, release_id, artifact_digest, completed),
            )
            updated = self._db.execute(
                "UPDATE deployment_operations SET status='succeeded',result_json=?,updated_at=? "
                "WHERE idempotency_key=? AND status='pending'",
                (result_json, completed, idempotency_key),
            )
            if updated.rowcount != 1:
                raise RuntimeError("deployment operation state changed unexpectedly")
            self._db.commit()
        except Exception:
            self._db.rollback()
            raise
        return {"decision": "applied", "market_id": market_id, "release_id": release_id,
                "artifact_digest": artifact_digest, "operation": operation,
                "target_result": dict(result)}

    def reconcile(self, idempotency_key: str) -> dict[str, object]:
        """Resolve an ambiguous operation using provider readback only.

        This method never repeats apply_release. Local release state advances
        only when readback proves the exact intended market/release/digest.
        """
        if not isinstance(idempotency_key, str) or not idempotency_key.strip():
            raise ValueError("idempotency_key must be non-empty")
        if self.target is None or not callable(getattr(self.target, "read_release", None)):
            return {"decision": "unresolved", "reason": "target_readback_unavailable"}
        operation = self._db.execute(
            "SELECT * FROM deployment_operations WHERE idempotency_key=?",
            (idempotency_key,),
        ).fetchone()
        if operation is None:
            return {"decision": "not_found"}
        if operation["status"] == "succeeded":
            return {"decision": "already_reconciled", "status": "succeeded"}
        if operation["status"] == "failed":
            return {"decision": "already_reconciled", "status": "failed"}
        if operation["status"] not in {"outcome_unknown", "pending"}:
            return {"decision": "unresolved", "reason": "operation_not_reconcilable"}
        observed_at = datetime.now(timezone.utc).isoformat()
        try:
            readback = self.target.read_release(market_id=operation["market_id"])
        except Exception as exc:
            self._db.execute(
                "INSERT INTO deployment_reconciliation_events "
                "(idempotency_key,market_id,outcome,observed_at) VALUES(?,?,?,?)",
                (idempotency_key, operation["market_id"],
                 "readback_unavailable:" + type(exc).__name__, observed_at),
            )
            self._db.commit()
            return {"decision": "unresolved", "reason": "target_readback_failed"}
        if self.readback_verifier is None:
            self._db.execute(
                "INSERT INTO deployment_reconciliation_events "
                "(idempotency_key,market_id,outcome,observed_at) VALUES(?,?,?,?)",
                (idempotency_key, operation["market_id"],
                 "readback_verifier_missing", observed_at),
            )
            self._db.commit()
            return {"decision": "unresolved", "reason": "provider_readback_verifier_unconfigured"}
        try:
            verified = (
                isinstance(readback, Mapping)
                and self.readback_verifier.verify(
                    readback, expected_market_id=operation["market_id"]
                ) is True
            )
        except Exception as exc:
            self._db.execute(
                "INSERT INTO deployment_reconciliation_events "
                "(idempotency_key,market_id,outcome,observed_at) VALUES(?,?,?,?)",
                (idempotency_key, operation["market_id"],
                 "readback_verification_error:" + type(exc).__name__, observed_at),
            )
            self._db.commit()
            return {"decision": "unresolved", "reason": "provider_readback_verification_failed"}
        if not verified:
            self._db.execute(
                "INSERT INTO deployment_reconciliation_events "
                "(idempotency_key,market_id,outcome,observed_at) VALUES(?,?,?,?)",
                (idempotency_key, operation["market_id"],
                 "readback_authentication_failed", observed_at),
            )
            self._db.commit()
            return {"decision": "unresolved", "reason": "provider_readback_authentication_failed"}
        try:
            validated = parse_provider_readback(
                readback, expected_market_id=operation["market_id"]
            )
            observed_release = validated.release_id
            observed_digest = validated.artifact_digest
            if (observed_release == operation["release_id"]
                    and observed_digest == operation["artifact_digest"]):
                outcome = "applied"
            elif (observed_release == operation["expected_current_release_id"]
                    and observed_digest == operation["expected_current_digest"]):
                outcome = "not_applied"
            else:
                outcome = "state_mismatch"
        except ValueError as exc:
            observed_release = readback.get("release_id") if isinstance(readback, Mapping) else None
            observed_digest = readback.get("artifact_digest") if isinstance(readback, Mapping) else None
            outcome = "invalid_readback:" + str(exc).replace(" ", "_")[:120]
        self._db.execute("BEGIN IMMEDIATE")
        try:
            self._db.execute(
                "INSERT INTO deployment_reconciliation_events "
                "(idempotency_key,market_id,observed_release_id,observed_digest,outcome,observed_at) "
                "VALUES(?,?,?,?,?,?)",
                (idempotency_key, operation["market_id"], observed_release,
                 observed_digest, outcome, observed_at),
            )
            if outcome == "applied":
                self._db.execute(
                    """INSERT INTO deployment_market_state
                    (market_id,current_release_id,current_digest,updated_at) VALUES(?,?,?,?)
                    ON CONFLICT(market_id) DO UPDATE SET
                    current_release_id=excluded.current_release_id,
                    current_digest=excluded.current_digest,updated_at=excluded.updated_at""",
                    (operation["market_id"], operation["release_id"],
                     operation["artifact_digest"], observed_at),
                )
                self._db.execute(
                    "UPDATE deployment_operations SET status='succeeded',updated_at=? "
                    "WHERE idempotency_key=? AND status IN ('outcome_unknown','pending')",
                    (observed_at, idempotency_key),
                )
            elif outcome == "not_applied":
                self._db.execute(
                    "UPDATE deployment_operations SET status='failed',updated_at=? "
                    "WHERE idempotency_key=? AND status IN ('outcome_unknown','pending')",
                    (observed_at, idempotency_key),
                )
            self._db.commit()
        except Exception:
            self._db.rollback()
            raise
        if outcome == "applied":
            return {"decision": "reconciled_applied", "release_id": operation["release_id"]}
        if outcome == "not_applied":
            return {"decision": "reconciled_not_applied"}
        return {"decision": "unresolved", "reason": outcome}

    def _deploy_verified_evidence(
        self, *, policy_evidence: ReleaseEvidence, release_id: str,
        expected_current_release_id: str | None, expected_current_digest: str | None = None,
        idempotency_key: str, authorization_id: str | None = None,
        now: datetime | None = None,
    ) -> dict[str, object]:
        """Internal execution primitive; use SignedEvidenceDeploymentGate.deploy publicly.

        Callers must authenticate and bind the signed evidence envelope before
        reaching this method. The adapter intentionally exposes no unsigned
        public deploy method.
        """
        if not isinstance(authorization_id, str) or not authorization_id.strip():
            return {"decision": "blocked", "reason": "deployment_authorization_missing"}
        gate = evaluate_release(self.gate_policy, policy_evidence, now=now)
        if gate["decision"] != "eligible_for_separate_deployment_authorization":
            return {"decision": "blocked", "reason": "release_gates_failed",
                    "gate_failures": gate["failures"]}
        try:
            artifact = self.registry.get_verified_artifact(
                policy_evidence.artifact_digest, market_id=policy_evidence.market_id,
                verification_keys=self.verification_keys,
            )
        except ValueError as exc:
            return {"decision": "blocked", "reason": str(exc)}
        return self._execute(
            operation="deploy", market_id=policy_evidence.market_id,
            artifact_digest=policy_evidence.artifact_digest, release_id=release_id,
            expected_current_release_id=expected_current_release_id,
            expected_current_digest=expected_current_digest,
            idempotency_key=idempotency_key, artifact=artifact,
        )

    def rollback(
        self, *, target_digest: str, market_id: str, release_id: str,
        expected_current_release_id: str, expected_current_digest: str | None = None,
        idempotency_key: str, authorized: bool,
    ) -> dict[str, object]:
        if authorized is not True:
            return {"decision": "blocked", "reason": "rollback_authorization_missing"}
        try:
            artifact = self.registry.get_verified_artifact(
                target_digest, market_id=market_id, verification_keys=self.verification_keys
            )
        except ValueError as exc:
            return {"decision": "blocked", "reason": str(exc)}
        return self._execute(
            operation="rollback", market_id=market_id, artifact_digest=target_digest,
            release_id=release_id, expected_current_release_id=expected_current_release_id,
            expected_current_digest=expected_current_digest,
            idempotency_key=idempotency_key, artifact=artifact,
        )

    def close(self) -> None:
        self._db.close()
