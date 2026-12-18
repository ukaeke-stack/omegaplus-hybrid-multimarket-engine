"""Durable provider challenge issuance and request-scoped lookup.

This registry issues opaque request IDs and nonces before an outbound provider
request. It stores no signing keys and does not authenticate provider responses.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import secrets
import sqlite3


@dataclass(frozen=True)
class ProviderChallenge:
    request_id: str
    nonce: str
    market_id: str
    provider_id: str
    issued_at: datetime
    expires_at: datetime


class SQLiteProviderChallengeRegistry:
    """Persist request-scoped challenges and resolve them only in exact context."""

    def __init__(self, database: str = ":memory:") -> None:
        if not isinstance(database, str) or not database.strip():
            raise ValueError("database must be a non-empty path")
        self._durable = database != ":memory:"
        self._db = sqlite3.connect(database, timeout=10.0)
        if database != ":memory:":
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.execute("PRAGMA synchronous=FULL")
        self._db.execute("""
            CREATE TABLE IF NOT EXISTS provider_challenges (
                request_id TEXT PRIMARY KEY,
                nonce TEXT NOT NULL UNIQUE,
                market_id TEXT NOT NULL,
                provider_id TEXT NOT NULL,
                issued_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                consumed_at TEXT
            )
        """)
        columns = {row[1] for row in self._db.execute("PRAGMA table_info(provider_challenges)")}
        if "consumed_at" not in columns:
            self._db.execute("ALTER TABLE provider_challenges ADD COLUMN consumed_at TEXT")
        self._db.commit()

    @property
    def is_durable(self) -> bool:
        return self._durable

    @staticmethod
    def _utc(value: datetime, name: str) -> datetime:
        if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
            raise ValueError(f"{name} must be timezone-aware")
        return value.astimezone(timezone.utc)

    def issue(
        self, *, market_id: str, provider_id: str,
        now: datetime | None = None,
        lifetime: timedelta = timedelta(minutes=2),
    ) -> ProviderChallenge:
        for value, name in ((market_id, "market_id"), (provider_id, "provider_id")):
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be non-empty")
        issued = self._utc(now or datetime.now(timezone.utc), "now")
        if not isinstance(lifetime, timedelta) or lifetime <= timedelta(0) or lifetime > timedelta(minutes=2):
            raise ValueError("challenge lifetime must be positive and at most two minutes")
        expires = issued + lifetime
        # Collision retries are bounded; a collision never overwrites a prior challenge.
        for _ in range(5):
            challenge = ProviderChallenge(
                request_id=secrets.token_urlsafe(24),
                nonce=secrets.token_urlsafe(32),
                market_id=market_id, provider_id=provider_id,
                issued_at=issued, expires_at=expires,
            )
            try:
                self._db.execute(
                    """INSERT INTO provider_challenges
                    (request_id,nonce,market_id,provider_id,issued_at,expires_at)
                    VALUES(?,?,?,?,?,?)""",
                    (challenge.request_id, challenge.nonce, market_id, provider_id,
                     issued.isoformat(), expires.isoformat()),
                )
                self._db.commit()
                return challenge
            except sqlite3.IntegrityError:
                self._db.rollback()
        raise RuntimeError("could not allocate a unique provider challenge")

    def resolve(self, *, market_id: str, request_id: str, provider_id: str,
                now: datetime | None = None) -> ProviderChallenge:
        """Resolve the full persisted challenge only in exact live context."""
        for value, name in ((market_id, "market_id"), (request_id, "request_id"),
                            (provider_id, "provider_id")):
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be non-empty")
        current = self._utc(now or datetime.now(timezone.utc), "now")
        row = self._db.execute(
            """SELECT request_id,nonce,market_id,provider_id,issued_at,expires_at,consumed_at
            FROM provider_challenges WHERE request_id=?""", (request_id,)
        ).fetchone()
        if row is None or row[2] != market_id or row[3] != provider_id:
            raise ValueError("provider challenge context mismatch")
        if row[6] is not None:
            raise ValueError("provider challenge has already been consumed")
        issued = datetime.fromisoformat(row[4])
        expires = datetime.fromisoformat(row[5])
        if current >= expires:
            raise ValueError("provider challenge has expired")
        return ProviderChallenge(
            request_id=row[0], nonce=row[1], market_id=row[2], provider_id=row[3],
            issued_at=issued, expires_at=expires,
        )

    def lookup(self, *, market_id: str, request_id: str, provider_id: str,
               now: datetime | None = None) -> tuple[str, str]:
        """Resolve only a live challenge matching request, market, and provider."""
        challenge = self.resolve(
            market_id=market_id, request_id=request_id,
            provider_id=provider_id, now=now,
        )
        return challenge.request_id, challenge.nonce

    def consume(
        self, *, request_id: str, nonce: str, market_id: str, provider_id: str,
        issued_at: datetime, expires_at: datetime, now: datetime | None = None,
    ) -> bool:
        """Atomically consume the exact issued challenge in its owning database."""
        current = self._utc(now or datetime.now(timezone.utc), "now")
        issued = self._utc(issued_at, "issued_at")
        expires = self._utc(expires_at, "expires_at")
        if expires <= issued or expires - issued > timedelta(minutes=2):
            raise ValueError("challenge lifetime is invalid")
        try:
            self._db.execute("BEGIN IMMEDIATE")
            cursor = self._db.execute(
                """UPDATE provider_challenges SET consumed_at=?
                WHERE request_id=? AND nonce=? AND market_id=? AND provider_id=?
                AND issued_at=? AND expires_at=? AND consumed_at IS NULL""",
                (current.isoformat(), request_id, nonce, market_id, provider_id,
                 issued.isoformat(), expires.isoformat()),
            )
            accepted = cursor.rowcount == 1 and current < expires
            if accepted:
                self._db.commit()
                return True
            self._db.rollback()
            return False
        except Exception:
            self._db.rollback()
            raise

    def close(self) -> None:
        self._db.close()
