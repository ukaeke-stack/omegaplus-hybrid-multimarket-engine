"""SQLite-backed RBAC assignment and append-only admin audit prototype.

SQLite is suitable for deterministic tests and a single-process deployment only.
Production multi-instance deployments must use a managed transactional database
and verified identity provider. Never accept Principal or role claims from a client.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from omegaplus_engine.admin.authz import Permission, Principal, Role, allowed


class AdminAuthorizationStore:
    """Persist scoped role assignments and their immutable audit events."""

    def __init__(self, database: str | Path = ":memory:") -> None:
        self._db = sqlite3.connect(str(database), isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys = ON")
        self._db.executescript("""
            CREATE TABLE IF NOT EXISTS admin_role_assignments (
                subject_id TEXT NOT NULL,
                account_id TEXT NOT NULL,
                role TEXT NOT NULL,
                assigned_by TEXT NOT NULL,
                assigned_at_utc TEXT NOT NULL,
                PRIMARY KEY (subject_id, account_id, role)
            );
            CREATE TABLE IF NOT EXISTS admin_audit_events (
                event_id TEXT PRIMARY KEY,
                actor_subject_id TEXT NOT NULL,
                target_subject_id TEXT NOT NULL,
                account_id TEXT NOT NULL,
                action TEXT NOT NULL,
                role TEXT NOT NULL,
                reason TEXT NOT NULL,
                occurred_at_utc TEXT NOT NULL,
                metadata_json TEXT NOT NULL
            );
            CREATE TRIGGER IF NOT EXISTS admin_audit_no_update
            BEFORE UPDATE ON admin_audit_events
            BEGIN SELECT RAISE(ABORT, 'admin audit events are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS admin_audit_no_delete
            BEFORE DELETE ON admin_audit_events
            BEGIN SELECT RAISE(ABORT, 'admin audit events are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS admin_assignments_no_update
            BEFORE UPDATE ON admin_role_assignments
            BEGIN SELECT RAISE(ABORT, 'role assignments must be revoked and reissued'); END;
        """)

    def close(self) -> None:
        self._db.close()

    def load_principal(
        self, subject_id: str, *, account_id: str, active: bool, mfa_verified: bool
    ) -> Principal | None:
        """Build one-account claims from storage, never from request payloads."""
        if (
            not isinstance(subject_id, str) or not subject_id.strip()
            or not isinstance(account_id, str) or not account_id.strip()
            or not isinstance(active, bool) or not active
            or not isinstance(mfa_verified, bool)
        ):
            return None
        rows = self._db.execute(
            "SELECT role FROM admin_role_assignments WHERE subject_id = ? AND account_id = ?",
            (subject_id, account_id),
        ).fetchall()
        if not rows:
            return None
        try:
            roles = frozenset(Role(row["role"]) for row in rows)
        except ValueError:
            return None
        return Principal(subject_id, roles, frozenset({account_id}), active=True, mfa_verified=mfa_verified)

    def assign_role(
        self,
        actor: Principal | None,
        *,
        target_subject_id: str,
        account_id: str,
        role: Role,
        reason: str,
        occurred_at_utc: datetime | None = None,
    ) -> str:
        """Assign a role only when the verified actor has scoped, MFA-backed authority."""
        if not allowed(actor, Permission.ROLES_ASSIGN, account_id=account_id):
            raise PermissionError("role assignment is not authorized")
        if not isinstance(target_subject_id, str) or not target_subject_id.strip():
            raise ValueError("target subject is required")
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError("reason is required")
        if not isinstance(role, Role) or role is Role.SUPER_ADMIN:
            raise ValueError("role must be a known, non-root administrative role")
        if target_subject_id == actor.subject_id:
            raise ValueError("administrators cannot grant roles to themselves")
        when = occurred_at_utc or datetime.now(timezone.utc)
        if when.tzinfo is None or when.utcoffset() is None:
            raise ValueError("occurred_at_utc must be timezone-aware")
        timestamp = when.astimezone(timezone.utc).isoformat()
        event_id = str(uuid4())
        self._db.execute("BEGIN IMMEDIATE")
        try:
            self._db.execute(
                """INSERT INTO admin_role_assignments
                   (subject_id, account_id, role, assigned_by, assigned_at_utc)
                   VALUES (?, ?, ?, ?, ?)""",
                (target_subject_id, account_id, role.value, actor.subject_id, timestamp),
            )
            self._db.execute(
                """INSERT INTO admin_audit_events
                   (event_id, actor_subject_id, target_subject_id, account_id,
                    action, role, reason, occurred_at_utc, metadata_json)
                   VALUES (?, ?, ?, ?, 'role.assigned', ?, ?, ?, ?)""",
                (event_id, actor.subject_id, target_subject_id, account_id,
                 role.value, reason.strip(), timestamp, json.dumps({"schema_version": 1})),
            )
            self._db.execute("COMMIT")
        except Exception:
            self._db.execute("ROLLBACK")
            raise
        return event_id

    def revoke_role(
        self,
        actor: Principal | None,
        *,
        target_subject_id: str,
        account_id: str,
        role: Role,
        reason: str,
        occurred_at_utc: datetime | None = None,
    ) -> str:
        """Revoke an assignment and append its audit event atomically."""
        if not allowed(actor, Permission.ROLES_ASSIGN, account_id=account_id):
            raise PermissionError("role revocation is not authorized")
        if not isinstance(target_subject_id, str) or not target_subject_id.strip():
            raise ValueError("target subject is required")
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError("reason is required")
        if not isinstance(role, Role) or role is Role.SUPER_ADMIN:
            raise ValueError("role must be a known, non-root administrative role")
        when = occurred_at_utc or datetime.now(timezone.utc)
        if when.tzinfo is None or when.utcoffset() is None:
            raise ValueError("occurred_at_utc must be timezone-aware")
        timestamp = when.astimezone(timezone.utc).isoformat()
        event_id = str(uuid4())
        self._db.execute("BEGIN IMMEDIATE")
        try:
            cursor = self._db.execute(
                """DELETE FROM admin_role_assignments
                   WHERE subject_id = ? AND account_id = ? AND role = ?""",
                (target_subject_id, account_id, role.value),
            )
            if cursor.rowcount != 1:
                raise KeyError("role assignment does not exist")
            self._db.execute(
                """INSERT INTO admin_audit_events
                   (event_id, actor_subject_id, target_subject_id, account_id,
                    action, role, reason, occurred_at_utc, metadata_json)
                   VALUES (?, ?, ?, ?, 'role.revoked', ?, ?, ?, ?)""",
                (event_id, actor.subject_id, target_subject_id, account_id,
                 role.value, reason.strip(), timestamp, json.dumps({"schema_version": 1})),
            )
            self._db.execute("COMMIT")
        except Exception:
            self._db.execute("ROLLBACK")
            raise
        return event_id

    def list_role_assignments(
        self, actor: Principal | None, *, account_id: str
    ) -> tuple[dict, ...]:
        """Return role assignments only to an authorized account-scoped administrator."""
        if not allowed(actor, Permission.ROLES_READ, account_id=account_id):
            raise PermissionError("role assignment access is not authorized")
        rows = self._db.execute(
            """SELECT subject_id, account_id, role, assigned_by, assigned_at_utc
               FROM admin_role_assignments WHERE account_id = ?
               ORDER BY subject_id, role""",
            (account_id,),
        ).fetchall()
        return tuple(dict(row) for row in rows)

    def list_audit_events(
        self, actor: Principal | None, *, account_id: str
    ) -> tuple[dict, ...]:
        """Return audit events only to an authorized, account-scoped auditor."""
        if not allowed(actor, Permission.AUDIT_READ, account_id=account_id):
            raise PermissionError("audit access is not authorized")
        rows = self._db.execute(
            """SELECT event_id, actor_subject_id, target_subject_id, account_id,
                      action, role, reason, occurred_at_utc, metadata_json
               FROM admin_audit_events WHERE account_id = ?
               ORDER BY occurred_at_utc, event_id""",
            (account_id,),
        ).fetchall()
        return tuple(dict(row) for row in rows)


__all__ = ["AdminAuthorizationStore"]
