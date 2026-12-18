"""Fail-closed, append-only eligibility state for each prediction market.

This registry is a control-plane record. It does not validate external evidence,
approve model quality, or deploy a champion. Approval requires a separately
verified evidence fingerprint and an accountable human actor.
"""
from __future__ import annotations
from contextlib import contextmanager
from datetime import datetime, timezone
from enum import Enum
import hashlib
import json
import math
import os
import sqlite3
import threading


class MarketEligibilityState(str, Enum):
    BENCHMARK_BLOCKED = "benchmark_blocked"
    VALIDATION_PENDING = "validation_pending"
    AWAITING_HUMAN_APPROVAL = "awaiting_human_approval"
    APPROVED = "approved"
    REJECTED = "rejected"
    SUSPENDED = "suspended"


def _aware_utc(value: datetime) -> str:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("occurred_at_utc must be timezone-aware")
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _fingerprint(value: str | None) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not value.startswith("sha256:") or len(value) != 71:
        raise ValueError("evidence_fingerprint must be a SHA-256 fingerprint")
    try:
        int(value[7:], 16)
    except ValueError as exc:
        raise ValueError("evidence_fingerprint must be a SHA-256 fingerprint") from exc
    return value


class MarketEligibilityRegistry:
    """SQLite-backed market gate; missing records are blocked, never approved."""

    def __init__(self, database: str = ":memory:", *, lock_timeout_seconds: float = 5.0) -> None:
        if isinstance(lock_timeout_seconds, bool) or not isinstance(lock_timeout_seconds, (int, float)):
            raise ValueError("lock_timeout_seconds must be a finite non-negative number")
        if not math.isfinite(lock_timeout_seconds) or lock_timeout_seconds < 0:
            raise ValueError("lock_timeout_seconds must be a finite non-negative number")
        self.lock_timeout_seconds = float(lock_timeout_seconds)
        self.database = str(database)
        self._db = sqlite3.connect(
            database, timeout=self.lock_timeout_seconds,
            check_same_thread=False, isolation_level=None,
        )
        self._db.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        self._db.executescript("""
            CREATE TABLE IF NOT EXISTS market_eligibility_events (
                sequence_id INTEGER PRIMARY KEY AUTOINCREMENT,
                event_id TEXT NOT NULL UNIQUE,
                market_id TEXT NOT NULL,
                state TEXT NOT NULL CHECK(state IN (
                    'benchmark_blocked', 'validation_pending',
                    'awaiting_human_approval', 'approved', 'rejected', 'suspended'
                )),
                reason TEXT NOT NULL,
                evidence_fingerprint TEXT,
                actor TEXT NOT NULL,
                occurred_at_utc TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_market_eligibility_latest
                ON market_eligibility_events(market_id, sequence_id);
            CREATE TRIGGER IF NOT EXISTS market_eligibility_events_no_update
                BEFORE UPDATE ON market_eligibility_events
                BEGIN SELECT RAISE(ABORT, 'market eligibility events are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS market_eligibility_events_no_delete
                BEFORE DELETE ON market_eligibility_events
                BEGIN SELECT RAISE(ABORT, 'market eligibility events are append-only'); END;
        """)

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def set_state(
        self, market_id: str, state: MarketEligibilityState | str, *,
        reason: str, actor: str, occurred_at_utc: datetime,
        evidence_fingerprint: str | None = None,
    ) -> dict:
        if not isinstance(market_id, str) or not market_id.strip():
            raise ValueError("market_id must be non-empty")
        market = market_id.strip()
        try:
            selected = MarketEligibilityState(state)
        except (TypeError, ValueError) as exc:
            raise ValueError("unknown market eligibility state") from exc
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError("reason must be non-empty")
        if not isinstance(actor, str) or not actor.strip():
            raise ValueError("actor must be non-empty and accountable")
        if actor.strip().casefold() in {"system", "automated", "anonymous"}:
            raise ValueError("state changes require an accountable actor")
        evidence = _fingerprint(evidence_fingerprint)
        if selected is MarketEligibilityState.APPROVED:
            if evidence is None:
                raise PermissionError("approval requires a verified evidence fingerprint")
            if actor.strip().casefold() in {"benchmark", "workflow", "ci"}:
                raise PermissionError("automated benchmark actors cannot approve a market")
        if not isinstance(occurred_at_utc, datetime) or occurred_at_utc.tzinfo is None or occurred_at_utc.utcoffset() is None:
            raise ValueError("occurred_at_utc must be timezone-aware")
        occurred = occurred_at_utc.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
        payload = {
            "market_id": market, "state": selected.value, "reason": reason.strip(),
            "evidence_fingerprint": evidence, "actor": actor.strip(),
            "occurred_at_utc": occurred,
        }
        encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
        event_id = "market_eligibility_" + hashlib.sha256(encoded.encode("utf-8")).hexdigest()[:24]
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                # A caller may retry after a lock timeout or lost response. The
                # deterministic event ID makes an exact retry idempotent.
                existing = self._db.execute(
                    "SELECT event_id, market_id, state, reason, evidence_fingerprint, actor, occurred_at_utc "
                    "FROM market_eligibility_events WHERE event_id = ?", (event_id,),
                ).fetchone()
                if existing is not None:
                    self._db.execute("COMMIT")
                    return dict(existing)
                latest = self._db.execute(
                    "SELECT state, evidence_fingerprint FROM market_eligibility_events "
                    "WHERE market_id = ? ORDER BY sequence_id DESC LIMIT 1", (market,),
                ).fetchone()
                if selected is MarketEligibilityState.APPROVED:
                    if latest is None or latest["state"] != MarketEligibilityState.AWAITING_HUMAN_APPROVAL.value:
                        raise PermissionError("approval requires a prior awaiting_human_approval state")
                    if latest["evidence_fingerprint"] != evidence:
                        raise PermissionError("approval evidence fingerprint must match the reviewed evidence package")
                self._db.execute(
                    "INSERT INTO market_eligibility_events "
                    "(event_id, market_id, state, reason, evidence_fingerprint, actor, occurred_at_utc) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (event_id, market, selected.value, reason.strip(), evidence, actor.strip(), occurred),
                )
                self._db.execute("COMMIT")
            except Exception:
                self._db.execute("ROLLBACK")
                raise
        return {"event_id": event_id, **payload}


    def set_state_with_retry(
        self, market_id: str, state: MarketEligibilityState | str, *,
        reason: str, actor: str, occurred_at_utc: datetime,
        evidence_fingerprint: str | None = None,
        max_attempts: int = 3,
        initial_backoff_seconds: float = 0.05,
        max_backoff_seconds: float = 0.5,
        incident_journal=None,
    ) -> dict:
        """Retry transient SQLite lock contention without changing event identity.

        This is an in-process bounded retry, not a durable queue. For failed
        suspension/rejection writes, an optional independent incident journal
        records the request as unconfirmed while the original error propagates.
        """
        import time

        if isinstance(max_attempts, bool) or not isinstance(max_attempts, int) or max_attempts < 1:
            raise ValueError("max_attempts must be a positive integer")
        for name, value in (
            ("initial_backoff_seconds", initial_backoff_seconds),
            ("max_backoff_seconds", max_backoff_seconds),
        ):
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
                raise ValueError(f"{name} must be a finite non-negative number")
        if max_backoff_seconds < initial_backoff_seconds:
            raise ValueError("max_backoff_seconds must be at least initial_backoff_seconds")

        def record_unconfirmed(error: sqlite3.OperationalError, attempts: int) -> None:
            if incident_journal is None:
                return
            try:
                selected_state = MarketEligibilityState(state)
            except (TypeError, ValueError):
                return
            if selected_state not in {MarketEligibilityState.SUSPENDED, MarketEligibilityState.REJECTED}:
                return
            try:
                journal_database = getattr(incident_journal, "database", None)
                if (journal_database is not None and os.path.realpath(os.path.abspath(str(journal_database)))
                        == os.path.realpath(os.path.abspath(self.database))):
                    raise ValueError("safety incident journal must use a separate database file")
                incident_journal.record_unconfirmed(
                    market_id=market_id, requested_state=selected_state.value,
                    reason=reason, actor=actor, source_database=self.database,
                    error=error, attempt_count=attempts,
                    occurred_at_utc=occurred_at_utc,
                )
            except Exception as journal_error:
                if hasattr(error, "add_note"):
                    error.add_note(
                        "The separate safety incident journal also failed; "
                        f"the safety state remains unconfirmed: {journal_error!r}"
                    )

        for attempt in range(max_attempts):
            try:
                return self.set_state(
                    market_id, state, reason=reason, actor=actor,
                    occurred_at_utc=occurred_at_utc,
                    evidence_fingerprint=evidence_fingerprint,
                )
            except sqlite3.OperationalError as exc:
                message = str(exc).casefold()
                if not any(token in message for token in ("locked", "busy")) or attempt + 1 >= max_attempts:
                    record_unconfirmed(exc, attempt + 1)
                    raise
                delay = min(
                    max_backoff_seconds,
                    initial_backoff_seconds * (2 ** attempt),
                )
                if delay:
                    time.sleep(delay)
        raise RuntimeError("unreachable retry state")


    @contextmanager
    def forecast_guard(self, market_id: str):
        """Reserve a brief eligibility-sensitive operation against suspension.

        Callers should not hold this writer reservation during model fitting.
        Check before and after computation, and hold it only around any
        eligibility-sensitive ledger append. This keeps safety suspension
        responsive while preventing stale forecasts from being published or
        recorded after suspension. This guard is research/shadow-only.
        """
        if not isinstance(market_id, str) or not market_id.strip():
            raise ValueError("market_id must be non-empty")
        market = market_id.strip()
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                row = self._db.execute(
                    "SELECT state FROM market_eligibility_events WHERE market_id = ? "
                    "ORDER BY sequence_id DESC LIMIT 1", (market,),
                ).fetchone()
                if row is None or row["state"] != MarketEligibilityState.APPROVED.value:
                    state = row["state"] if row is not None else MarketEligibilityState.BENCHMARK_BLOCKED.value
                    raise PermissionError(f"market is not approved for forecasting: {state}")
                yield dict(row)
                self._db.execute("COMMIT")
            except BaseException:
                self._db.execute("ROLLBACK")
                raise

    @contextmanager
    def promotion_guard(self, market_id: str, evidence_fingerprint: str):
        """Serialize champion promotion against eligibility changes.

        BEGIN IMMEDIATE holds SQLite's writer reservation until the caller has
        committed its champion update. Other processes cannot suspend or reject
        this market between the eligibility check and that update. The ledgers
        remain separate transactions; this is safe ordering, not distributed
        atomic commit.
        """
        if not isinstance(market_id, str) or not market_id.strip():
            raise ValueError("market_id must be non-empty")
        evidence = _fingerprint(evidence_fingerprint)
        if evidence is None:
            raise ValueError("promotion requires an evidence fingerprint")
        market = market_id.strip()
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                row = self._db.execute(
                    "SELECT event_id, market_id, state, reason, evidence_fingerprint, actor, occurred_at_utc "
                    "FROM market_eligibility_events WHERE market_id = ? "
                    "ORDER BY sequence_id DESC LIMIT 1", (market,),
                ).fetchone()
                if row is None or row["state"] != MarketEligibilityState.APPROVED.value:
                    state = row["state"] if row is not None else MarketEligibilityState.BENCHMARK_BLOCKED.value
                    raise PermissionError(f"market is not approved for champion promotion: {state}")
                if row["evidence_fingerprint"] != evidence:
                    raise PermissionError("market approval does not bind this exact promotion assessment")
                yield dict(row)
                self._db.execute("COMMIT")
            except BaseException:
                self._db.execute("ROLLBACK")
                raise

    def get_state(self, market_id: str) -> dict:
        if not isinstance(market_id, str) or not market_id.strip():
            raise ValueError("market_id must be non-empty")
        market = market_id.strip()
        with self._lock:
            row = self._db.execute(
                "SELECT event_id, market_id, state, reason, evidence_fingerprint, actor, occurred_at_utc "
                "FROM market_eligibility_events WHERE market_id = ? "
                "ORDER BY sequence_id DESC LIMIT 1", (market,),
            ).fetchone()
        if row is None:
            return {
                "market_id": market, "state": "benchmark_blocked",
                "reason": "no eligibility record exists; fail-closed default",
                "evidence_fingerprint": None, "actor": "registry",
                "occurred_at_utc": None, "eligible": False,
            }
        result = dict(row)
        result["eligible"] = result["state"] == MarketEligibilityState.APPROVED.value
        return result

    def list_events(self, market_id: str) -> list[dict]:
        if not isinstance(market_id, str) or not market_id.strip():
            raise ValueError("market_id must be non-empty")
        with self._lock:
            rows = self._db.execute(
                "SELECT event_id, market_id, state, reason, evidence_fingerprint, actor, occurred_at_utc "
                "FROM market_eligibility_events WHERE market_id = ? "
                "ORDER BY sequence_id", (market_id.strip(),),
            ).fetchall()
        return [dict(row) for row in rows]
