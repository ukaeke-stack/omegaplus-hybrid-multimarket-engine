"""Per-reviewer authentication and least-privilege authorization primitives.

Transport-neutral foundation only: no HTTP routes, sessions, or public
account-management endpoint is exposed by this module.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import hmac
import os
from pathlib import Path
import re
import secrets
import sqlite3
import threading
import time


_ITERATIONS = 310_000
_ROLES = frozenset({"viewer", "reviewer", "admin"})
_PERMISSIONS = {
    "viewer": frozenset({"identity_candidates:read"}),
    "reviewer": frozenset({"identity_candidates:read", "identity_candidates:approve"}),
    "admin": frozenset({
        "identity_candidates:read", "identity_candidates:approve", "reviewers:manage",
        "reviewer_audit:read",
    }),
}
_USERNAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{1,63}$")

def _epoch_value(value: object | None, *, default_now: bool) -> float:
    """Validate an epoch input consistently; reject bools, NaN and infinities."""
    if value is None:
        if default_now:
            return time.time()
        raise ValueError("epoch timestamp is required")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("epoch timestamp must be a finite non-negative number")
    result = float(value)
    if not (0 <= result < float("inf")):
        raise ValueError("epoch timestamp must be a finite non-negative number")
    return result



@dataclass(frozen=True, slots=True)
class ReviewerPrincipal:
    username: str
    role: str
    _issuer: object = field(repr=False, compare=False)

    def __post_init__(self) -> None:
        if not isinstance(self.username, str) or not _USERNAME.fullmatch(self.username):
            raise ValueError("principal username is invalid")
        if self.role not in _ROLES:
            raise ValueError("principal role is invalid")


class ReviewerAuthenticationError(Exception):
    """Raised when authentication or reviewer authorization fails."""


class ReviewerAccountStore:
    """SQLite accounts with salted PBKDF2 verifiers and store-issued principals."""

    def __init__(self, database: str | Path = ":memory:") -> None:
        self._issuer = object()
        self._db = sqlite3.connect(str(database), check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        self._db.execute("""
            CREATE TABLE IF NOT EXISTS reviewer_auth_audit (
                event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                event_type TEXT NOT NULL,
                actor_username TEXT,
                subject_username TEXT,
                outcome TEXT NOT NULL,
                created_at_utc TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
            )
        """)
        self._db.executescript("""
            CREATE TRIGGER IF NOT EXISTS reviewer_auth_audit_no_update
            BEFORE UPDATE ON reviewer_auth_audit
            BEGIN SELECT RAISE(ABORT, 'reviewer auth audit is append-only'); END;
            CREATE TRIGGER IF NOT EXISTS reviewer_auth_audit_no_delete
            BEFORE DELETE ON reviewer_auth_audit
            BEGIN SELECT RAISE(ABORT, 'reviewer auth audit is append-only'); END;
        """)
        self._db.execute("""
            CREATE TABLE IF NOT EXISTS reviewer_accounts (
                username TEXT PRIMARY KEY,
                password_salt BLOB NOT NULL,
                password_hash BLOB NOT NULL,
                role TEXT NOT NULL CHECK(role IN ('viewer','reviewer','admin')),
                active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1)),
                created_by TEXT NOT NULL,
                created_at_utc TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
            )
        """)
        self._db.execute("""
            CREATE TABLE IF NOT EXISTS reviewer_sessions (
                token_hash TEXT PRIMARY KEY,
                username TEXT NOT NULL REFERENCES reviewer_accounts(username),
                created_at_epoch REAL NOT NULL,
                expires_at_epoch REAL NOT NULL,
                revoked_at_epoch REAL
            )
        """)
        self._db.execute(
            "CREATE INDEX IF NOT EXISTS idx_reviewer_sessions_username "
            "ON reviewer_sessions(username, revoked_at_epoch)"
        )

    @staticmethod
    def _validate_password(password: str) -> None:
        if not isinstance(password, str) or len(password) < 14 or len(password) > 1024:
            raise ValueError("password must contain 14 to 1024 characters")

    @staticmethod
    def _derive(password: str, salt: bytes) -> bytes:
        return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _ITERATIONS, dklen=32)

    def _principal(self, username: str, role: str) -> ReviewerPrincipal:
        return ReviewerPrincipal(username, role, self._issuer)

    def _audit(
        self, event_type: str, actor: str | None, subject: str | None, outcome: str
    ) -> None:
        self._db.execute(
            "INSERT INTO reviewer_auth_audit(event_type,actor_username,subject_username,outcome) "
            "VALUES (?,?,?,?)",
            (event_type, actor, subject, outcome),
        )

    def audit_events(
        self, actor: ReviewerPrincipal, *, limit: int = 100
    ) -> tuple[dict[str, object], ...]:
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 1000:
            raise ValueError("limit must be an integer from 1 to 1000")
        with self._lock:
            # Authorization and data retrieval share one lock so a concurrent
            # deactivation cannot leave a stale admin reading the audit trail.
            self._require_permission_locked(actor, "reviewer_audit:read")
            rows = self._db.execute(
                "SELECT event_id,event_type,actor_username,subject_username,outcome,created_at_utc "
                "FROM reviewer_auth_audit ORDER BY event_id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return tuple(dict(row) for row in rows)

    def audit_events_with_session(
        self, token: str, *, limit: int = 100,
        now_epoch: float | None = None,
    ) -> tuple[dict[str, object], ...]:
        """Read audit events through a live session with current admin permission."""
        # Keep session resolution and audit authorization/read in one SQLite
        # read transaction. A concurrent revocation or role change on another
        # connection cannot slip between the session check and audit query.
        with self._lock:
            self._db.execute("BEGIN")
            try:
                principal = self.authenticate_session(token, now_epoch=now_epoch)
                if principal is None:
                    raise ReviewerAuthenticationError(
                        "reviewer session is invalid, expired or revoked"
                    )
                events = self.audit_events(principal, limit=limit)
                self._db.execute("COMMIT")
                return events
            except Exception:
                self._db.execute("ROLLBACK")
                raise

    def bootstrap_admin(self, username: str, password: str) -> ReviewerPrincipal:
        """Create the first administrator exactly once; no caller identity is accepted."""
        if not isinstance(username, str) or not _USERNAME.fullmatch(username):
            raise ValueError("username must be 2-64 safe identifier characters")
        self._validate_password(password)
        salt = os.urandom(16)
        digest = self._derive(password, salt)
        with self._lock:
            # The database write lock, not a process-local Python lock, makes
            # the one-time bootstrap safe across multiple store instances.
            self._db.execute("BEGIN IMMEDIATE")
            try:
                count = int(
                    self._db.execute("SELECT COUNT(*) FROM reviewer_accounts").fetchone()[0]
                )
                if count:
                    raise ReviewerAuthenticationError(
                        "administrator bootstrap is already closed"
                    )
                self._db.execute(
                    """INSERT INTO reviewer_accounts
                       (username,password_salt,password_hash,role,created_by)
                       VALUES (?,?,?,'admin','one-time-bootstrap')""",
                    (username, salt, digest),
                )
                self._audit("admin_bootstrap", None, username, "success")
                self._db.execute("COMMIT")
            except Exception as exc:
                self._db.execute("ROLLBACK")
                if isinstance(exc, ReviewerAuthenticationError):
                    raise
                if isinstance(exc, sqlite3.IntegrityError):
                    raise ReviewerAuthenticationError(
                        "administrator bootstrap failed"
                    ) from exc
                raise
        return self._principal(username, "admin")

    def _require_permission_locked(
        self, principal: ReviewerPrincipal, permission: str
    ) -> None:
        if not isinstance(principal, ReviewerPrincipal) or principal._issuer is not self._issuer:
            raise ReviewerAuthenticationError("principal was not authenticated by this account store")
        row = self._db.execute(
            "SELECT role, active FROM reviewer_accounts WHERE username=?",
            (principal.username,),
        ).fetchone()
        if row is None or not bool(row["active"]) or row["role"] != principal.role:
            raise ReviewerAuthenticationError("reviewer account is inactive or its role has changed")
        if permission not in _PERMISSIONS.get(str(row["role"]), frozenset()):
            raise ReviewerAuthenticationError("reviewer permission denied")

    def require_permission(self, principal: ReviewerPrincipal, permission: str) -> None:
        with self._lock:
            self._require_permission_locked(principal, permission)

    def create_account(
        self, username: str, password: str, role: str, *,
        provisioned_by: ReviewerPrincipal,
    ) -> ReviewerPrincipal:
        self.require_permission(provisioned_by, "reviewers:manage")
        if not isinstance(username, str) or not _USERNAME.fullmatch(username):
            raise ValueError("username must be 2-64 safe identifier characters")
        self._validate_password(password)
        if not isinstance(role, str) or role not in _ROLES:
            raise ValueError("unsupported reviewer role")
        salt = os.urandom(16)
        digest = self._derive(password, salt)
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                self._require_permission_locked(provisioned_by, "reviewers:manage")
                self._db.execute(
                    """INSERT INTO reviewer_accounts
                       (username,password_salt,password_hash,role,created_by)
                       VALUES (?,?,?,?,?)""",
                    (username, salt, digest, role, provisioned_by.username),
                )
                self._audit("account_created", provisioned_by.username, username, "success")
                self._db.execute("COMMIT")
            except Exception as exc:
                self._db.execute("ROLLBACK")
                if isinstance(exc, sqlite3.IntegrityError):
                    raise ValueError("reviewer account already exists") from exc
                raise
        return self._principal(username, role)

    def authenticate(self, username: str, password: str) -> ReviewerPrincipal | None:
        if (
            not isinstance(username, str)
            or not isinstance(password, str)
            or len(username) > 64
            or len(password) > 1024
        ):
            return None
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM reviewer_accounts WHERE username=?", (username,)
            ).fetchone()
        salt = bytes(row["password_salt"]) if row else b"omegaplus-dummy!!"
        expected = bytes(row["password_hash"]) if row else self._derive("not-a-real-password", salt)
        try:
            supplied = self._derive(password, salt)
        except (UnicodeError, ValueError):
            return None
        if row is None or not hmac.compare_digest(supplied, expected) or not bool(row["active"]):
            with self._lock:
                self._audit(
                    "login", None, username if row is not None else None, "failure"
                )
            return None
        with self._lock:
            # Re-read to avoid issuing a principal for an account disabled
            # between password verification and principal creation.
            current = self._db.execute(
                "SELECT role,active FROM reviewer_accounts WHERE username=?",
                (username,),
            ).fetchone()
            if current is None or not bool(current["active"]) or current["role"] != row["role"]:
                self._audit("login", None, username, "failure")
                return None
            self._audit("login", username, username, "success")
            return self._principal(str(username), str(current["role"]))

    def create_session(
        self, principal: ReviewerPrincipal, *, ttl_seconds: int = 3600,
        now_epoch: float | None = None,
    ) -> str:
        """Issue a random opaque bearer token; only its SHA-256 digest is stored."""
        if isinstance(ttl_seconds, bool) or not isinstance(ttl_seconds, int) or not 60 <= ttl_seconds <= 86400:
            raise ValueError("ttl_seconds must be an integer from 60 to 86400")
        now = _epoch_value(now_epoch, default_now=True)
        token = secrets.token_urlsafe(32)
        digest = hashlib.sha256(token.encode("ascii")).hexdigest()
        with self._lock:
            # Recheck under a database write lock so another store instance
            # cannot deactivate the account between authorization and issuance.
            self._db.execute("BEGIN IMMEDIATE")
            try:
                self._require_permission_locked(principal, "identity_candidates:read")
                self._db.execute(
                    "INSERT INTO reviewer_sessions(token_hash,username,created_at_epoch,expires_at_epoch) "
                    "VALUES (?,?,?,?)",
                    (digest, principal.username, now, now + ttl_seconds),
                )
                self._audit("session_created", principal.username, principal.username, "success")
                self._db.execute("COMMIT")
            except Exception:
                self._db.execute("ROLLBACK")
                raise
        return token

    def authenticate_session(
        self, token: str, *, now_epoch: float | None = None,
    ) -> ReviewerPrincipal | None:
        """Resolve an opaque session token and re-check current account status/role."""
        if not isinstance(token, str) or not 40 <= len(token) <= 128:
            return None
        try:
            digest = hashlib.sha256(token.encode("ascii")).hexdigest()
        except UnicodeEncodeError:
            return None
        try:
            now = _epoch_value(now_epoch, default_now=True)
        except ValueError:
            return None
        with self._lock:
            row = self._db.execute(
                """SELECT s.expires_at_epoch,s.revoked_at_epoch,a.username,a.role,a.active
                   FROM reviewer_sessions s
                   JOIN reviewer_accounts a ON a.username=s.username
                   WHERE s.token_hash=?""",
                (digest,),
            ).fetchone()
            if (
                row is None or row["revoked_at_epoch"] is not None
                or float(row["expires_at_epoch"]) <= now or not bool(row["active"])
            ):
                return None
            return self._principal(str(row["username"]), str(row["role"]))

    def revoke_session(self, token: str, *, now_epoch: float | None = None) -> bool:
        """Revoke one opaque session token without retaining the bearer secret."""
        if not isinstance(token, str) or not 40 <= len(token) <= 128:
            return False
        try:
            digest = hashlib.sha256(token.encode("ascii")).hexdigest()
        except UnicodeEncodeError:
            return False
        now = _epoch_value(now_epoch, default_now=True)
        with self._lock:
            # Serialize revocation across independent store instances so a
            # token can produce at most one successful revocation audit event.
            self._db.execute("BEGIN IMMEDIATE")
            try:
                row = self._db.execute(
                    "SELECT username,revoked_at_epoch FROM reviewer_sessions WHERE token_hash=?",
                    (digest,),
                ).fetchone()
                if row is None or row["revoked_at_epoch"] is not None:
                    self._db.execute("ROLLBACK")
                    return False
                self._db.execute(
                    "UPDATE reviewer_sessions SET revoked_at_epoch=? WHERE token_hash=?",
                    (now, digest),
                )
                self._audit("session_revoked", str(row["username"]), str(row["username"]), "success")
                self._db.execute("COMMIT")
                return True
            except Exception:
                self._db.execute("ROLLBACK")
                raise

    def set_active(
        self, username: str, active: bool, *, actor: ReviewerPrincipal
    ) -> None:
        if not isinstance(active, bool):
            raise ValueError("active must be boolean")
        with self._lock:
            # Serialize administrator-count checks across independent store
            # instances sharing the same SQLite database.
            self._db.execute("BEGIN IMMEDIATE")
            try:
                self._require_permission_locked(actor, "reviewers:manage")
                row = self._db.execute(
                    "SELECT role, active FROM reviewer_accounts WHERE username=?",
                    (username,),
                ).fetchone()
                if row is None:
                    raise KeyError(f"unknown reviewer account: {username}")
                if not active and row["role"] == "admin" and bool(row["active"]):
                    active_admins = int(self._db.execute(
                        "SELECT COUNT(*) FROM reviewer_accounts "
                        "WHERE role='admin' AND active=1"
                    ).fetchone()[0])
                    if active_admins <= 1:
                        raise ReviewerAuthenticationError(
                            "cannot deactivate the last active administrator"
                        )
                self._db.execute(
                    "UPDATE reviewer_accounts SET active=? WHERE username=?",
                    (int(active), username),
                )
                self._audit(
                    "account_activated" if active else "account_deactivated",
                    actor.username, username, "success",
                )
                self._db.execute("COMMIT")
            except Exception:
                self._db.execute("ROLLBACK")
                raise

    def close(self) -> None:
        with self._lock:
            self._db.close()

