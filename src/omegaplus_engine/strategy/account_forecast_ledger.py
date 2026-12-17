"""Account-scoped, append-only SQLite store for published forecast records.

This repository is separate from the global candidate/champion shadow ledger:
publication records belong to an account, while shadow evidence belongs to a
shared model-evaluation cohort.
"""
from __future__ import annotations

import base64
import json
import sqlite3
import threading
from pathlib import Path
from typing import Any


def _required(value: str, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string")
    return value.strip()


def _encode_cursor(account_id: str, created_at: str, forecast_id: str) -> str:
    raw = json.dumps(
        [account_id, created_at, forecast_id], separators=(",", ":"), ensure_ascii=True
    ).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _decode_cursor(cursor: str, account_id: str) -> tuple[str, str]:
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
        decoded = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("cursor is invalid") from exc
    if (
        not isinstance(decoded, list) or len(decoded) != 3
        or decoded[0] != account_id
        or not all(isinstance(part, str) and part for part in decoded)
    ):
        raise ValueError("cursor does not belong to this account or is malformed")
    return decoded[1], decoded[2]


class AccountScopedForecastLedger:
    """Read/write adapter for immutable account-owned published forecasts.

    Callers must supply the account identity obtained from authenticated
    authorization. This class enforces account predicates in SQL; it does not
    authenticate principals or decide whether they may access an account.
    """

    def __init__(self, database: str | Path = ":memory:") -> None:
        self._db = sqlite3.connect(
            str(database), check_same_thread=False, isolation_level=None
        )
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys = ON")
        self._lock = threading.RLock()
        self._db.executescript("""
            CREATE TABLE IF NOT EXISTS published_forecasts (
                account_id TEXT NOT NULL,
                forecast_id TEXT NOT NULL,
                market_id TEXT NOT NULL,
                candidate_id TEXT NOT NULL,
                published_at_utc TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                PRIMARY KEY(account_id, forecast_id)
            );
            CREATE INDEX IF NOT EXISTS idx_published_forecasts_account_page
                ON published_forecasts(
                    account_id, market_id, candidate_id,
                    published_at_utc, forecast_id
                );
            CREATE TRIGGER IF NOT EXISTS published_forecasts_no_update
                BEFORE UPDATE ON published_forecasts
                BEGIN SELECT RAISE(ABORT, 'published forecasts are immutable'); END;
            CREATE TRIGGER IF NOT EXISTS published_forecasts_no_delete
                BEFORE DELETE ON published_forecasts
                BEGIN SELECT RAISE(ABORT, 'published forecasts are immutable'); END;
        """)

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def record_published_forecast(
        self, account_id: str, market_id: str, candidate_id: str,
        forecast_id: str, published_at_utc: str, payload: dict[str, Any],
    ) -> dict[str, str]:
        account = _required(account_id, "account_id")
        market = _required(market_id, "market_id")
        candidate = _required(candidate_id, "candidate_id")
        identifier = _required(forecast_id, "forecast_id")
        published = _required(published_at_utc, "published_at_utc")
        if not isinstance(payload, dict):
            raise ValueError("payload must be an object")
        encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
        with self._lock:
            existing = self._db.execute(
                """SELECT market_id, candidate_id, published_at_utc, payload_json
                   FROM published_forecasts
                   WHERE account_id = ? AND forecast_id = ?""",
                (account, identifier),
            ).fetchone()
            if existing is not None:
                expected = (market, candidate, published, encoded)
                actual = tuple(existing)
                if actual != expected:
                    raise ValueError("forecast_id already exists with conflicting publication data")
                return {"forecast_id": identifier, "status": "existing_forecast_reused"}
            self._db.execute(
                """INSERT INTO published_forecasts
                   (account_id, forecast_id, market_id, candidate_id,
                    published_at_utc, payload_json)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (account, identifier, market, candidate, published, encoded),
            )
        return {"forecast_id": identifier, "status": "forecast_recorded"}

    def list_forecasts_page_for_account(
        self, account_id: str, market_id: str, candidate_id: str, *,
        limit: int = 50, cursor: str | None = None,
    ) -> dict[str, Any]:
        account = _required(account_id, "account_id")
        market = _required(market_id, "market_id")
        candidate = _required(candidate_id, "candidate_id")
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
            raise ValueError("limit must be an integer between 1 and 100")
        after: tuple[str, str] | None = None
        if cursor is not None:
            token = _required(cursor, "cursor")
            after = _decode_cursor(token, account)
        sql = """SELECT forecast_id, published_at_utc, payload_json
                 FROM published_forecasts
                 WHERE account_id = ? AND market_id = ? AND candidate_id = ?"""
        params: list[Any] = [account, market, candidate]
        if after is not None:
            sql += " AND (published_at_utc, forecast_id) > (?, ?)"
            params.extend(after)
        sql += " ORDER BY published_at_utc, forecast_id LIMIT ?"
        params.append(limit + 1)
        with self._lock:
            rows = self._db.execute(sql, params).fetchall()
        has_more = len(rows) > limit
        visible = rows[:limit]
        items = []
        for row in visible:
            item = json.loads(row["payload_json"])
            if not isinstance(item, dict):
                raise RuntimeError("stored forecast payload is not an object")
            item.setdefault("forecast_id", row["forecast_id"])
            item.setdefault("published_at_utc", row["published_at_utc"])
            items.append(item)
        next_cursor = None
        if has_more and visible:
            last = visible[-1]
            next_cursor = _encode_cursor(
                account, last["published_at_utc"], last["forecast_id"]
            )
        return {"items": items, "next_cursor": next_cursor, "has_more": has_more}
