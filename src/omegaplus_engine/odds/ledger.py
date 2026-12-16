"""Append-only SQLite persistence for validated odds quote observations."""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from omegaplus_engine.odds.quotes import OddsQuote


_SCHEMA = """
CREATE TABLE IF NOT EXISTS odds_quotes (
    quote_id TEXT PRIMARY KEY,
    match_id TEXT NOT NULL,
    source_id TEXT NOT NULL,
    bookmaker_id TEXT NOT NULL,
    market_id TEXT NOT NULL,
    selection TEXT NOT NULL,
    line REAL,
    decimal_odds REAL NOT NULL CHECK(decimal_odds > 1.0),
    quoted_at_utc TEXT NOT NULL,
    retrieved_at_utc TEXT NOT NULL,
    kickoff_utc TEXT NOT NULL,
    source_record_id TEXT NOT NULL,
    raw_payload_sha256 TEXT NOT NULL,
    source_terms_reference TEXT NOT NULL,
    licence_status TEXT NOT NULL CHECK(licence_status IN ('pending','approved','rejected')),
    record_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_odds_quotes_fixture
    ON odds_quotes(match_id, market_id, retrieved_at_utc);
CREATE INDEX IF NOT EXISTS idx_odds_quotes_source
    ON odds_quotes(source_id, bookmaker_id, retrieved_at_utc);
CREATE TRIGGER IF NOT EXISTS odds_quotes_no_update
BEFORE UPDATE ON odds_quotes
BEGIN SELECT RAISE(ABORT, 'odds quotes are append-only'); END;
CREATE TRIGGER IF NOT EXISTS odds_quotes_no_delete
BEFORE DELETE ON odds_quotes
BEGIN SELECT RAISE(ABORT, 'odds quotes are append-only'); END;
"""


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _record(quote: OddsQuote) -> dict[str, Any]:
    return {
        "quote_id": quote.quote_id,
        "match_id": quote.match_id,
        "source_id": quote.source_id,
        "bookmaker_id": quote.bookmaker_id,
        "market_id": quote.market_id,
        "selection": quote.selection,
        "decimal_odds": quote.decimal_odds,
        "quoted_at_utc": _iso(quote.quoted_at_utc),
        "retrieved_at_utc": _iso(quote.retrieved_at_utc),
        "kickoff_utc": _iso(quote.kickoff_utc),
        "source_record_id": quote.source_record_id,
        "raw_payload_sha256": quote.raw_payload_sha256,
        "source_terms_reference": quote.source_terms_reference,
        "licence_status": quote.licence_status,
        "line": quote.line,
    }


class OddsQuoteLedger:
    """Persist immutable quote observations; identical retries are idempotent."""

    def __init__(self, database: str | Path = ":memory:") -> None:
        self.database = str(database)
        self._lock = threading.RLock()
        self._connection = sqlite3.connect(
            self.database, check_same_thread=False, isolation_level=None
        )
        self._connection.row_factory = sqlite3.Row
        self._connection.execute("PRAGMA foreign_keys = ON")
        self._connection.execute("PRAGMA busy_timeout = 5000")
        if self.database != ":memory:":
            self._connection.execute("PRAGMA journal_mode = WAL")
        self._connection.executescript(_SCHEMA)

    def close(self) -> None:
        with self._lock:
            self._connection.close()

    def append(self, quote: OddsQuote) -> str:
        """Append a validated quote, rejecting quote-ID reuse with changed data."""
        if not isinstance(quote, OddsQuote):
            raise ValueError("quote must be an OddsQuote")
        record = _record(quote)
        encoded = json.dumps(record, sort_keys=True, separators=(",", ":"), allow_nan=False)
        values = (
            quote.quote_id, quote.match_id, quote.source_id, quote.bookmaker_id,
            quote.market_id, quote.selection, quote.line, quote.decimal_odds,
            record["quoted_at_utc"], record["retrieved_at_utc"], record["kickoff_utc"],
            quote.source_record_id, quote.raw_payload_sha256,
            quote.source_terms_reference, quote.licence_status, encoded,
        )
        with self._lock:
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                existing = self._connection.execute(
                    "SELECT record_json FROM odds_quotes WHERE quote_id = ?",
                    (quote.quote_id,),
                ).fetchone()
                if existing is not None:
                    if existing["record_json"] != encoded:
                        raise ValueError("quote_id collision with different quote evidence")
                    self._connection.execute("COMMIT")
                    return quote.quote_id
                self._connection.execute(
                    """INSERT INTO odds_quotes (
                        quote_id, match_id, source_id, bookmaker_id, market_id,
                        selection, line, decimal_odds, quoted_at_utc, retrieved_at_utc,
                        kickoff_utc, source_record_id, raw_payload_sha256,
                        source_terms_reference, licence_status, record_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    values,
                )
                self._connection.execute("COMMIT")
                return quote.quote_id
            except Exception:
                self._connection.execute("ROLLBACK")
                raise

    def get(self, quote_id: str) -> dict[str, Any]:
        with self._lock:
            row = self._connection.execute(
                "SELECT record_json FROM odds_quotes WHERE quote_id = ?", (quote_id,)
            ).fetchone()
        if row is None:
            raise KeyError(f"unknown quote_id: {quote_id}")
        return json.loads(row["record_json"])

    def list_quotes(
        self,
        *,
        match_id: str | None = None,
        market_id: str | None = None,
        source_id: str | None = None,
        eligible_only: bool = False,
        as_of_utc: datetime | None = None,
    ) -> list[dict[str, Any]]:
        """Return quotes in deterministic retrieval order with optional filters."""
        clauses: list[str] = []
        params: list[Any] = []
        for column, value in (
            ("match_id", match_id), ("market_id", market_id), ("source_id", source_id)
        ):
            if value is not None:
                clauses.append(f"{column} = ?")
                params.append(value)
        if eligible_only:
            clauses.append("licence_status = 'approved'")
        if as_of_utc is not None:
            if as_of_utc.tzinfo is None or as_of_utc.utcoffset() is None:
                raise ValueError("as_of_utc must be timezone-aware")
            clauses.append("retrieved_at_utc <= ?")
            params.append(_iso(as_of_utc))
        query = "SELECT record_json FROM odds_quotes"
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        query += " ORDER BY retrieved_at_utc, quote_id"
        with self._lock:
            rows = self._connection.execute(query, params).fetchall()
        return [json.loads(row["record_json"]) for row in rows]

    def count(self, *, eligible_only: bool = False) -> int:
        query = "SELECT COUNT(*) FROM odds_quotes"
        if eligible_only:
            query += " WHERE licence_status = 'approved'"
        with self._lock:
            return int(self._connection.execute(query).fetchone()[0])

    def coverage_report(
        self,
        *,
        as_of_utc: datetime,
        max_age: Any,
        eligible_only: bool = True,
    ) -> dict[str, Any]:
        """Summarize fresh/stale quote coverage at a point-in-time cutoff.

        max_age is a datetime.timedelta. Quotes retrieved after the cutoff are
        excluded; pending/rejected sources are excluded by default.
        """
        from datetime import timedelta

        if not isinstance(max_age, timedelta) or max_age.total_seconds() <= 0:
            raise ValueError("max_age must be a positive timedelta")
        if as_of_utc.tzinfo is None or as_of_utc.utcoffset() is None:
            raise ValueError("as_of_utc must be timezone-aware")
        cutoff = _iso(as_of_utc)
        rows = self.list_quotes(
            eligible_only=eligible_only, as_of_utc=as_of_utc
        )
        fresh_after = (as_of_utc.astimezone(timezone.utc) - max_age).isoformat().replace("+00:00", "Z")
        fresh = [
            row for row in rows
            if row["retrieved_at_utc"] >= fresh_after
        ]
        stale = [row for row in rows if row["retrieved_at_utc"] < fresh_after]
        def counts(items: list[dict[str, Any]], key: str) -> dict[str, int]:
            result: dict[str, int] = {}
            for item in items:
                result[item[key]] = result.get(item[key], 0) + 1
            return dict(sorted(result.items()))
        return {
            "as_of_utc": cutoff,
            "max_age_seconds": int(max_age.total_seconds()),
            "licence_approved_only": eligible_only,
            "total_quotes": len(rows),
            "fresh_quotes": len(fresh),
            "stale_quotes": len(stale),
            "freshness_ratio": len(fresh) / len(rows) if rows else None,
            "fresh_by_bookmaker": counts(fresh, "bookmaker_id"),
            "fresh_by_market": counts(fresh, "market_id"),
            "stale_by_bookmaker": counts(stale, "bookmaker_id"),
            "stale_by_market": counts(stale, "market_id"),
        }
