"""Account-isolated append-only ledger for published forecasts and settlements.

Published forecast payloads are immutable. Account identity is part of every
primary/foreign key so a forecast identifier may safely be reused by another
account without crossing tenant boundaries.
"""
from __future__ import annotations

import base64
import hashlib
import json
import sqlite3
from datetime import datetime
from typing import Any


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def _required_text(value: str, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be non-empty")
    return value.strip()


class AccountScopedForecastLedger:
    """SQLite-backed forecast ledger with tenant-scoped reads and immutable rows."""

    def __init__(self, database: str = ":memory:") -> None:
        self._db = sqlite3.connect(database)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys = ON")
        self._db.executescript("""
            CREATE TABLE IF NOT EXISTS published_forecasts (
                sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                account_id TEXT NOT NULL,
                market_id TEXT NOT NULL,
                candidate_id TEXT NOT NULL,
                forecast_id TEXT NOT NULL,
                published_at_utc TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                payload_sha256 TEXT NOT NULL,
                UNIQUE(account_id, forecast_id)
            );
            CREATE INDEX IF NOT EXISTS idx_forecasts_page
                ON published_forecasts(account_id, market_id, candidate_id, sequence);
            CREATE TRIGGER IF NOT EXISTS published_forecasts_no_update
                BEFORE UPDATE ON published_forecasts
                BEGIN SELECT RAISE(ABORT, 'published forecast is immutable'); END;
            CREATE TRIGGER IF NOT EXISTS published_forecasts_no_delete
                BEFORE DELETE ON published_forecasts
                BEGIN SELECT RAISE(ABORT, 'published forecast is immutable'); END;

            CREATE TABLE IF NOT EXISTS fixture_bindings (
                account_id TEXT NOT NULL,
                forecast_id TEXT NOT NULL,
                canonical_match_id TEXT NOT NULL,
                competition TEXT NOT NULL,
                home_team TEXT NOT NULL,
                away_team TEXT NOT NULL,
                kickoff_utc TEXT NOT NULL,
                mapping_provenance TEXT NOT NULL,
                reviewed_by TEXT NOT NULL,
                bound_at_utc TEXT NOT NULL,
                PRIMARY KEY(account_id, forecast_id),
                FOREIGN KEY(account_id, forecast_id)
                    REFERENCES published_forecasts(account_id, forecast_id)
            );
            CREATE TRIGGER IF NOT EXISTS fixture_bindings_no_update
                BEFORE UPDATE ON fixture_bindings
                BEGIN SELECT RAISE(ABORT, 'fixture binding is immutable'); END;
            CREATE TRIGGER IF NOT EXISTS fixture_bindings_no_delete
                BEFORE DELETE ON fixture_bindings
                BEGIN SELECT RAISE(ABORT, 'fixture binding is immutable'); END;

            CREATE TABLE IF NOT EXISTS verified_settlements (
                sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                account_id TEXT NOT NULL,
                settlement_id TEXT NOT NULL,
                forecast_id TEXT NOT NULL,
                market_id TEXT NOT NULL,
                candidate_id TEXT NOT NULL,
                canonical_match_id TEXT NOT NULL,
                home_goals INTEGER NOT NULL,
                away_goals INTEGER NOT NULL,
                outcome INTEGER NOT NULL,
                source_provenance TEXT NOT NULL,
                settled_at_utc TEXT NOT NULL,
                UNIQUE(account_id, settlement_id),
                UNIQUE(account_id, forecast_id),
                FOREIGN KEY(account_id, forecast_id)
                    REFERENCES published_forecasts(account_id, forecast_id)
            );
            CREATE INDEX IF NOT EXISTS idx_settlements_scope
                ON verified_settlements(account_id, market_id, candidate_id, sequence);
            CREATE TRIGGER IF NOT EXISTS verified_settlements_no_update
                BEFORE UPDATE ON verified_settlements
                BEGIN SELECT RAISE(ABORT, 'verified settlement is immutable'); END;
            CREATE TRIGGER IF NOT EXISTS verified_settlements_no_delete
                BEFORE DELETE ON verified_settlements
                BEGIN SELECT RAISE(ABORT, 'verified settlement is immutable'); END;
        """)
        self._db.commit()

    def record_published_forecast(
        self, account_id: str, market_id: str, candidate_id: str,
        forecast_id: str, published_at: str, payload: dict[str, Any],
    ) -> dict[str, str]:
        account_id = _required_text(account_id, "account_id")
        market_id = _required_text(market_id, "market_id")
        candidate_id = _required_text(candidate_id, "candidate_id")
        forecast_id = _required_text(forecast_id, "forecast_id")
        published_at = _required_text(published_at, "published_at")
        if not isinstance(payload, dict):
            raise ValueError("payload must be an object")
        try:
            parsed = datetime.fromisoformat(published_at.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("published_at must be an ISO-8601 timestamp") from exc
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise ValueError("published_at must include a timezone")
        payload_json = _canonical(payload)
        digest = hashlib.sha256(payload_json.encode("utf-8")).hexdigest()
        existing = self._db.execute(
            "SELECT market_id,candidate_id,published_at_utc,payload_sha256 "
            "FROM published_forecasts WHERE account_id=? AND forecast_id=?",
            (account_id, forecast_id),
        ).fetchone()
        if existing:
            if (existing["market_id"], existing["candidate_id"], existing["published_at_utc"],
                existing["payload_sha256"]) != (market_id, candidate_id, published_at, digest):
                raise ValueError("conflicting reuse of published forecast identifier")
            return {"status": "existing_forecast_reused"}
        self._db.execute(
            "INSERT INTO published_forecasts "
            "(account_id,market_id,candidate_id,forecast_id,published_at_utc,payload_json,payload_sha256) "
            "VALUES (?,?,?,?,?,?,?)",
            (account_id, market_id, candidate_id, forecast_id, published_at, payload_json, digest),
        )
        self._db.commit()
        return {"status": "forecast_recorded"}

    def list_forecasts_page_for_account(
        self, account_id: str, market_id: str, candidate_id: str,
        limit: int = 50, cursor: str | None = None,
    ) -> dict[str, Any]:
        account_id = _required_text(account_id, "account_id")
        market_id = _required_text(market_id, "market_id")
        candidate_id = _required_text(candidate_id, "candidate_id")
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
            raise ValueError("limit must be an integer between 1 and 100")
        after = 0
        if cursor is not None:
            try:
                raw = base64.urlsafe_b64decode(cursor.encode("ascii") + b"=" * (-len(cursor) % 4))
                token = json.loads(raw.decode("utf-8"))
                if set(token) != {"account_id", "market_id", "candidate_id", "after"}:
                    raise ValueError
                if (token["account_id"], token["market_id"], token["candidate_id"]) != (
                    account_id, market_id, candidate_id
                ):
                    raise ValueError("cursor does not belong to this account or query")
                if isinstance(token["after"], bool) or not isinstance(token["after"], int) or token["after"] < 0:
                    raise ValueError
                after = token["after"]
            except ValueError as exc:
                if "does not belong" in str(exc):
                    raise
                raise ValueError("malformed cursor") from exc
            except Exception as exc:
                raise ValueError("malformed cursor") from exc
        rows = self._db.execute(
            "SELECT sequence,forecast_id,published_at_utc,payload_json,market_id,candidate_id "
            "FROM published_forecasts WHERE account_id=? AND market_id=? AND candidate_id=? "
            "AND sequence>? ORDER BY sequence LIMIT ?",
            (account_id, market_id, candidate_id, after, limit + 1),
        ).fetchall()
        has_more = len(rows) > limit
        page = rows[:limit]
        items = []
        for row in page:
            item = dict(row)
            item.pop("sequence")
            item["published_at"] = item.pop("published_at_utc")
            item.update(json.loads(item.pop("payload_json")))
            items.append(item)
        next_cursor = None
        if has_more and page:
            token = {"account_id": account_id, "market_id": market_id,
                     "candidate_id": candidate_id, "after": page[-1]["sequence"]}
            next_cursor = base64.urlsafe_b64encode(_canonical(token).encode()).decode().rstrip("=")
        return {"items": items, "has_more": has_more, "next_cursor": next_cursor}

    def record_fixture_binding(
        self, account_id: str, forecast_id: str, *, canonical_match_id: str,
        competition: str, home_team: str, away_team: str, kickoff_utc: str,
        mapping_provenance: str, reviewed_by: str, bound_at_utc: str,
    ) -> dict[str, str]:
        fields = {name: _required_text(value, name) for name, value in {
            "account_id": account_id, "forecast_id": forecast_id,
            "canonical_match_id": canonical_match_id, "competition": competition,
            "home_team": home_team, "away_team": away_team, "kickoff_utc": kickoff_utc,
            "mapping_provenance": mapping_provenance, "reviewed_by": reviewed_by,
            "bound_at_utc": bound_at_utc,
        }.items()}
        existing = self.get_fixture_binding_for_account(account_id, forecast_id)
        if existing:
            if any(existing[k] != v for k, v in fields.items() if k != "account_id"):
                raise ValueError("conflicting fixture binding")
            return {"status": "existing_binding_reused"}
        self._db.execute(
            "INSERT INTO fixture_bindings VALUES (?,?,?,?,?,?,?,?,?,?)",
            tuple(fields[k] for k in ("account_id","forecast_id","canonical_match_id","competition",
                  "home_team","away_team","kickoff_utc","mapping_provenance","reviewed_by","bound_at_utc")),
        )
        self._db.commit()
        return {"status": "fixture_bound"}

    def get_fixture_binding_for_account(self, account_id: str, forecast_id: str):
        row = self._db.execute(
            "SELECT * FROM fixture_bindings WHERE account_id=? AND forecast_id=?",
            (_required_text(account_id, "account_id"), _required_text(forecast_id, "forecast_id")),
        ).fetchone()
        return dict(row) if row else None

    def _record_verified_settlement(self, *, account_id: str, settlement_id: str,
            forecast_id: str, market_id: str, candidate_id: str, canonical_match_id: str,
            home_goals: int, away_goals: int, outcome: int, source_provenance: dict,
            settled_at_utc: str) -> None:
        self._db.execute(
            "INSERT INTO verified_settlements "
            "(account_id,settlement_id,forecast_id,market_id,candidate_id,canonical_match_id,"
            "home_goals,away_goals,outcome,source_provenance,settled_at_utc) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (account_id, settlement_id, forecast_id, market_id, candidate_id, canonical_match_id,
             home_goals, away_goals, outcome, _canonical(source_provenance), settled_at_utc),
        )
        self._db.commit()

    def list_verified_settlements_for_account(self, account_id: str, market_id: str, candidate_id: str):
        rows = self._db.execute(
            "SELECT * FROM verified_settlements WHERE account_id=? AND market_id=? AND candidate_id=? "
            "ORDER BY sequence",
            (_required_text(account_id,"account_id"), _required_text(market_id,"market_id"),
             _required_text(candidate_id,"candidate_id")),
        ).fetchall()
        return [dict(row) for row in rows]

    def close(self) -> None:
        self._db.close()
