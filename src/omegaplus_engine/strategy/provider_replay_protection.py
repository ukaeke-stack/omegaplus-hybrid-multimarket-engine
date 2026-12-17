"""Durable one-time challenge consumption for provider response verification.

This is replay-state infrastructure, not a signature verifier. A production
verifier must authenticate the signed bytes or transport peer before trusting
provider claims, then consume the bound challenge exactly once.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import sqlite3


class ReplayProtectionStore:
    """Atomically consume provider request challenges using a durable SQLite key."""

    def __init__(self, database: str = ":memory:") -> None:
        if not isinstance(database, str) or not database.strip():
            raise ValueError("database must be a non-empty path")
        self._db = sqlite3.connect(database, timeout=5.0)
        if database != ":memory:":
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.execute("PRAGMA synchronous=FULL")
        self._db.execute("""
            CREATE TABLE IF NOT EXISTS consumed_provider_challenges (
                request_id TEXT PRIMARY KEY,
                nonce TEXT NOT NULL UNIQUE,
                market_id TEXT NOT NULL,
                provider_id TEXT NOT NULL,
                issued_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                consumed_at TEXT NOT NULL
            )
        """)
        self._db.commit()

    @staticmethod
    def _timestamp(value: datetime, name: str) -> datetime:
        if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
            raise ValueError(f"{name} must be timezone-aware")
        return value.astimezone(timezone.utc)

    def consume(
        self, *, request_id: str, nonce: str, market_id: str, provider_id: str,
        issued_at: datetime, expires_at: datetime, now: datetime | None = None,
        max_lifetime: timedelta = timedelta(minutes=2),
        max_future_skew: timedelta = timedelta(seconds=5),
    ) -> bool:
        """Return False for replay; reject malformed, expired, or misbounded challenges."""
        for value, name in ((request_id, "request_id"), (nonce, "nonce"),
                            (market_id, "market_id"), (provider_id, "provider_id")):
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be non-empty")
        issued = self._timestamp(issued_at, "issued_at")
        expires = self._timestamp(expires_at, "expires_at")
        current = self._timestamp(now or datetime.now(timezone.utc), "now")
        lifetime = expires - issued
        if lifetime <= timedelta(0) or lifetime > max_lifetime:
            raise ValueError("challenge lifetime is invalid")
        if issued - current > max_future_skew:
            raise ValueError("challenge was issued in the future")
        if current >= expires:
            raise ValueError("challenge has expired")
        consumed = current.isoformat()
        try:
            self._db.execute("BEGIN IMMEDIATE")
            self._db.execute(
                """INSERT INTO consumed_provider_challenges
                (request_id,nonce,market_id,provider_id,issued_at,expires_at,consumed_at)
                VALUES(?,?,?,?,?,?,?)""",
                (request_id, nonce, market_id, provider_id, issued.isoformat(),
                 expires.isoformat(), consumed),
            )
            self._db.commit()
            return True
        except sqlite3.IntegrityError:
            self._db.rollback()
            return False

    def close(self) -> None:
        self._db.close()
