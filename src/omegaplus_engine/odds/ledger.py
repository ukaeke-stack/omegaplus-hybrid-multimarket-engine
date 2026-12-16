"""Append-only SQLite persistence for validated odds quote observations."""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from omegaplus_engine.odds.quotes import OddsQuote
from omegaplus_engine.odds.source_reviews import SourceLicenceReview
from omegaplus_engine.odds.model_approvals import ModelValueApproval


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
CREATE TABLE IF NOT EXISTS source_licence_reviews (
 review_id TEXT PRIMARY KEY, source_id TEXT NOT NULL,
 decision TEXT NOT NULL CHECK(decision IN ('pending','approved','rejected')),
 terms_reference TEXT NOT NULL, evidence_reference TEXT NOT NULL, reviewer_id TEXT NOT NULL,
 reviewed_at_utc TEXT NOT NULL, effective_from_utc TEXT NOT NULL, expires_at_utc TEXT,
 record_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_source_reviews_lookup
 ON source_licence_reviews(source_id, terms_reference, effective_from_utc);
CREATE TRIGGER IF NOT EXISTS source_reviews_no_update BEFORE UPDATE ON source_licence_reviews
 BEGIN SELECT RAISE(ABORT, 'source reviews are append-only'); END;
CREATE TRIGGER IF NOT EXISTS source_reviews_no_delete BEFORE DELETE ON source_licence_reviews
 BEGIN SELECT RAISE(ABORT, 'source reviews are append-only'); END;
CREATE TABLE IF NOT EXISTS model_value_approvals (
 approval_id TEXT PRIMARY KEY, model_id TEXT NOT NULL, model_version TEXT NOT NULL,
 market_id TEXT NOT NULL, dataset_fingerprint TEXT NOT NULL, feature_version TEXT NOT NULL,
 evidence_reference TEXT NOT NULL, approver_id TEXT NOT NULL, approved_at_utc TEXT NOT NULL,
 effective_from_utc TEXT NOT NULL, expires_at_utc TEXT, record_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_model_approvals_identity
 ON model_value_approvals(model_id, model_version, market_id, effective_from_utc);
CREATE TRIGGER IF NOT EXISTS model_approvals_no_update BEFORE UPDATE ON model_value_approvals
 BEGIN SELECT RAISE(ABORT, 'model approvals are append-only'); END;
CREATE TRIGGER IF NOT EXISTS model_approvals_no_delete BEFORE DELETE ON model_value_approvals
 BEGIN SELECT RAISE(ABORT, 'model approvals are append-only'); END;
"""


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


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

    def append_source_review(self, review: SourceLicenceReview) -> str:
        """Append a human/governance source-terms decision."""
        if not isinstance(review, SourceLicenceReview):
            raise ValueError("review must be a SourceLicenceReview")
        record = {
            "review_id": review.review_id, "source_id": review.source_id,
            "decision": review.decision, "terms_reference": review.terms_reference,
            "evidence_reference": review.evidence_reference, "reviewer_id": review.reviewer_id,
            "reviewed_at_utc": _iso(review.reviewed_at_utc),
            "effective_from_utc": _iso(review.effective_from_utc),
            "expires_at_utc": _iso(review.expires_at_utc) if review.expires_at_utc else None,
        }
        encoded = json.dumps(record, sort_keys=True, separators=(",", ":"))
        with self._lock:
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                old = self._connection.execute("SELECT record_json FROM source_licence_reviews WHERE review_id = ?", (review.review_id,)).fetchone()
                if old is not None:
                    if old["record_json"] != encoded:
                        raise ValueError("review_id collision with different review evidence")
                    self._connection.execute("COMMIT")
                    return review.review_id
                self._connection.execute(
                    """INSERT INTO source_licence_reviews
                    (review_id, source_id, decision, terms_reference, evidence_reference,
                     reviewer_id, reviewed_at_utc, effective_from_utc, expires_at_utc, record_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (review.review_id, review.source_id, review.decision, review.terms_reference,
                     review.evidence_reference, review.reviewer_id, record["reviewed_at_utc"],
                     record["effective_from_utc"], record["expires_at_utc"], encoded),
                )
                self._connection.execute("COMMIT")
                return review.review_id
            except Exception:
                self._connection.execute("ROLLBACK")
                raise

    def append_model_value_approval(self, approval: ModelValueApproval) -> str:
        """Persist an explicit human-governance model approval immutably."""
        if not isinstance(approval, ModelValueApproval):
            raise ValueError("approval must be a ModelValueApproval")
        record = {
            "approval_id": approval.approval_id, "model_id": approval.model_id,
            "model_version": approval.model_version, "market_id": approval.market_id,
            "dataset_fingerprint": approval.dataset_fingerprint,
            "feature_version": approval.feature_version,
            "evidence_reference": approval.evidence_reference, "approver_id": approval.approver_id,
            "approved_at_utc": _iso(approval.approved_at_utc),
            "effective_from_utc": _iso(approval.effective_from_utc),
            "expires_at_utc": _iso(approval.expires_at_utc) if approval.expires_at_utc else None,
        }
        encoded = json.dumps(record, sort_keys=True, separators=(",", ":"))
        with self._lock:
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                old = self._connection.execute(
                    "SELECT record_json FROM model_value_approvals WHERE approval_id = ?",
                    (approval.approval_id,),
                ).fetchone()
                if old is not None:
                    if old["record_json"] != encoded:
                        raise ValueError("approval_id collision with different approval evidence")
                    self._connection.execute("COMMIT")
                    return approval.approval_id
                self._connection.execute(
                    """INSERT INTO model_value_approvals
                    (approval_id, model_id, model_version, market_id, dataset_fingerprint,
                     feature_version, evidence_reference, approver_id, approved_at_utc,
                     effective_from_utc, expires_at_utc, record_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (approval.approval_id, approval.model_id, approval.model_version,
                     approval.market_id, approval.dataset_fingerprint, approval.feature_version,
                     approval.evidence_reference, approval.approver_id, record["approved_at_utc"],
                     record["effective_from_utc"], record["expires_at_utc"], encoded),
                )
                self._connection.execute("COMMIT")
                return approval.approval_id
            except Exception:
                self._connection.execute("ROLLBACK")
                raise

    def get_model_value_approval(self, approval_id: str) -> dict[str, Any]:
        with self._lock:
            row = self._connection.execute(
                "SELECT record_json FROM model_value_approvals WHERE approval_id = ?",
                (approval_id,),
            ).fetchone()
        if row is None:
            raise KeyError(f"unknown model approval_id: {approval_id}")
        return json.loads(row["record_json"])

    def _source_approved_at(self, source_id: str, terms_reference: str, at_utc: str) -> bool:
        with self._lock:
            rows = self._connection.execute(
                """SELECT record_json FROM source_licence_reviews
                WHERE source_id = ? AND terms_reference = ?
                AND reviewed_at_utc <= ? AND effective_from_utc <= ?
                ORDER BY effective_from_utc DESC, reviewed_at_utc DESC, review_id DESC""",
                (source_id, terms_reference, at_utc, at_utc),
            ).fetchall()
        if not rows:
            return False
        latest = json.loads(rows[0]["record_json"])
        return latest["decision"] == "approved" and (
            latest["expires_at_utc"] is None or at_utc < latest["expires_at_utc"]
        )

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
        records = [json.loads(row["record_json"]) for row in rows]
        if eligible_only:
            records = [r for r in records if r["licence_status"] == "approved"
                and self._source_approved_at(r["source_id"], r["source_terms_reference"], r["retrieved_at_utc"])
                and (as_of_utc is None or self._source_approved_at(
                    r["source_id"], r["source_terms_reference"], _iso(as_of_utc)
                ))]
        return records

    def count(self, *, eligible_only: bool = False) -> int:
        if eligible_only:
            return len(self.list_quotes(eligible_only=True))
        with self._lock:
            return int(self._connection.execute("SELECT COUNT(*) FROM odds_quotes").fetchone()[0])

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
        fresh_after = _iso(as_of_utc.astimezone(timezone.utc) - max_age)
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
