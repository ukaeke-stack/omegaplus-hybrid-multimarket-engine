"""Per-reviewer authentication and least-privilege authorization primitives.

This module is deliberately transport-neutral. It does not create HTTP routes,
sessions, or a public user-management interface.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import hmac
import os
from pathlib import Path
import re
import sqlite3
import threading


_ITERATIONS = 310_000
_ROLES = frozenset({"viewer", "reviewer", "admin"})
_PERMISSIONS = {
    "viewer": frozenset({"identity_candidates:read"}),
    "reviewer": frozenset({"identity_candidates:read", "identity_candidates:approve"}),
    "admin": frozenset({
        "identity_candidates:read", "identity_candidates:approve",
        "reviewers:manage",
    }),
}
_USERNAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{1,63}$")


@dataclass(frozen=True, slots=True)
class ReviewerPrincipal:
    username: str
    role: str

    def __post_init__(self) -> None:
        if not isinstance(self.username, str) or not _USERNAME.fullmatch(self.username):
            raise ValueError("principal username is invalid")
        if self.role not in _ROLES:
            raise ValueError("principal role is invalid")


class ReviewerAuthenticationError(Exception):
    """Raised when reviewer credentials or provisioning authorization fail."""


class ReviewerAccountStore:
    """SQLite reviewer accounts with salted PBKDF2 password verifiers."""

    def __init__(self, database: str | Path = ":memory:") -> None:
        self._db = sqlite3.connect(
            str(database), check_same_thread=False, isolation_level=None
        )
        self._db.row_factory = sqlite3.Row
        self._lock = threading.RLock()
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

    @staticmethod
    def _validate_password(password: str) -> None:
        if not isinstance(password, str) or len(password) < 14 or len(password) > 1024:
            raise ValueError("password must contain 14 to 1024 characters")

    @staticmethod
    def _derive(password: str, salt: bytes) -> bytes:
        return hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), salt, _ITERATIONS, dklen=32
        )

    def create_account(
        self, username: str, password: str, role: str, *,
        provisioned_by: ReviewerPrincipal,
    ) -> ReviewerPrincipal:
        if not isinstance(provisioned_by, ReviewerPrincipal):
            raise ReviewerAuthenticationError("authenticated administrator required")
        require_reviewer_permission(provisioned_by, "reviewers:manage")
        if not isinstance(username, str) or not _USERNAME.fullmatch(username):
            raise ValueError("username must be 2-64 safe identifier characters")
        self._validate_password(password)
        if role not in _ROLES:
            raise ValueError("unsupported reviewer role")
        salt = os.urandom(16)
        digest = self._derive(password, salt)
        with self._lock:
            try:
                self._db.execute(
                    """INSERT INTO reviewer_accounts
                       (username,password_salt,password_hash,role,created_by)
                       VALUES (?,?,?,?,?)""",
                    (username, salt, digest, role, provisioned_by.username),
                )
            except sqlite3.IntegrityError as exc:
                raise ValueError("reviewer account already exists") from exc
        return ReviewerPrincipal(username, role)

    def authenticate(self, username: str, password: str) -> ReviewerPrincipal | None:
        if not isinstance(username, str) or not isinstance(password, str):
            return None
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM reviewer_accounts WHERE username=?", (username,)
            ).fetchone()
        # A fixed dummy salt/hash keeps unknown-user attempts on the KDF path.
        salt = bytes(row["password_salt"]) if row else b"omegaplus-dummy!!"
        expected = bytes(row["password_hash"]) if row else self._derive(
            "not-a-real-password", salt
        )
        try:
            supplied = self._derive(password, salt)
        except (UnicodeError, ValueError):
            return None
        valid = hmac.compare_digest(supplied, expected)
        if row is None or not valid or not bool(row["active"]):
            return None
        return ReviewerPrincipal(str(row["username"]), str(row["role"]))

    def set_active(
        self, username: str, active: bool, *, actor: ReviewerPrincipal
    ) -> None:
        require_reviewer_permission(actor, "reviewers:manage")
        if not isinstance(active, bool):
            raise ValueError("active must be boolean")
        with self._lock:
            cursor = self._db.execute(
                "UPDATE reviewer_accounts SET active=? WHERE username=?",
                (int(active), username),
            )
        if cursor.rowcount != 1:
            raise KeyError(f"unknown reviewer account: {username}")

    def close(self) -> None:
        with self._lock:
            self._db.close()


def require_reviewer_permission(
    principal: ReviewerPrincipal, permission: str
) -> None:
    """Fail closed unless the authenticated principal has the exact permission."""
    if not isinstance(principal, ReviewerPrincipal):
        raise ReviewerAuthenticationError("authenticated reviewer required")
    if permission not in _PERMISSIONS.get(principal.role, frozenset()):
        raise ReviewerAuthenticationError("reviewer permission denied")
