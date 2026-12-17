"""Account-scoped append-only SQLite store for published forecasts and settlements.

Publication records are account-owned and deliberately separate from shared
candidate/champion shadow-evaluation evidence.
"""
from __future__ import annotations

import base64
from datetime import datetime, timezone
import json
import sqlite3
import threading
from pathlib import Path
from typing import Any


def _required(value: str, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string")
    return value.strip()


def _utc_timestamp(value: str, name: str) -> str:
    raw = _required(value, name)
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{name} must be an ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{name} must include a timezone")
    return parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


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
    """Account-owned immutable forecasts and verified settlement audit records.

    The caller must supply account identity from a trusted authorization layer.
    This repository enforces SQL account scope; it does not authenticate users,
    authorize account membership, or independently authenticate result sources.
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
                forecast_id TEXT NOT NULL,
                account_id TEXT NOT NULL,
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

            CREATE TABLE IF NOT EXISTS verified_settlement_audit (
                settlement_id TEXT PRIMARY KEY,
                account_id TEXT NOT NULL,
                forecast_id TEXT NOT NULL,
                market_id TEXT NOT NULL,
                candidate_id TEXT NOT NULL,
                home_goals INTEGER NOT NULL CHECK(home_goals >= 0),
                away_goals INTEGER NOT NULL CHECK(away_goals >= 0),
                outcome INTEGER NOT NULL CHECK(outcome IN (0, 1)),
                source_provenance TEXT NOT NULL,
                settled_at_utc TEXT NOT NULL,
                retrieved_at_utc TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                UNIQUE(account_id, forecast_id),
                FOREIGN KEY(account_id, forecast_id)
                    REFERENCES published_forecasts(account_id, forecast_id)
            );
            CREATE INDEX IF NOT EXISTS idx_verified_settlement_account_scope
                ON verified_settlement_audit(account_id, market_id, candidate_id, settled_at_utc);
            CREATE TRIGGER IF NOT EXISTS verified_settlement_no_update
                BEFORE UPDATE ON verified_settlement_audit
                BEGIN SELECT RAISE(ABORT, 'verified settlement audit is immutable'); END;
            CREATE TRIGGER IF NOT EXISTS verified_settlement_no_delete
                BEFORE DELETE ON verified_settlement_audit
                BEGIN SELECT RAISE(ABORT, 'verified settlement audit is immutable'); END;

            CREATE TABLE IF NOT EXISTS account_forecast_fixture_bindings (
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
                binding_fingerprint TEXT NOT NULL,
                PRIMARY KEY(account_id, forecast_id),
                FOREIGN KEY(account_id, forecast_id)
                    REFERENCES published_forecasts(account_id, forecast_id)
            );
            CREATE INDEX IF NOT EXISTS idx_fixture_binding_canonical_match
                ON account_forecast_fixture_bindings(account_id, canonical_match_id);
            CREATE TRIGGER IF NOT EXISTS fixture_binding_no_update
                BEFORE UPDATE ON account_forecast_fixture_bindings
                BEGIN SELECT RAISE(ABORT, 'fixture bindings are immutable'); END;
            CREATE TRIGGER IF NOT EXISTS fixture_binding_no_delete
                BEFORE DELETE ON account_forecast_fixture_bindings
                BEGIN SELECT RAISE(ABORT, 'fixture bindings are immutable'); END;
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
        published = _utc_timestamp(published_at_utc, "published_at_utc")
        if not isinstance(payload, dict):
            raise ValueError("payload must be an object")
        encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
        with self._lock:
            existing = self._db.execute(
                """SELECT market_id, candidate_id, published_at_utc, payload_json
                   FROM published_forecasts WHERE account_id = ? AND forecast_id = ?""",
                (account, identifier),
            ).fetchone()
            if existing is not None:
                if tuple(existing) != (market, candidate, published, encoded):
                    raise ValueError("forecast_id already exists with conflicting publication data")
                return {"forecast_id": identifier, "status": "existing_forecast_reused"}
            self._db.execute(
                """INSERT INTO published_forecasts
                   (forecast_id, account_id, market_id, candidate_id, published_at_utc, payload_json)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (identifier, account, market, candidate, published, encoded),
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
            after = _decode_cursor(_required(cursor, "cursor"), account)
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
            next_cursor = _encode_cursor(account, last["published_at_utc"], last["forecast_id"])
        return {"items": items, "next_cursor": next_cursor, "has_more": has_more}

    def record_verified_settlement(
        self, account_id: str, forecast_id: str, settlement_id: str, *,
        home_goals: int, away_goals: int, source_provenance: str,
        settled_at_utc: str, retrieved_at_utc: str,
    ) -> dict[str, str]:
        """Record a source-attributed full-time score and derived Over 2.5 outcome.

        The upstream source adapter is responsible for authenticating provenance
        and confirming the fixture is final. This method validates score/time
        shape, binds the audit row to the account-owned forecast, and prevents
        conflicting second settlements.
        """
        account = _required(account_id, "account_id")
        forecast = _required(forecast_id, "forecast_id")
        settlement = _required(settlement_id, "settlement_id")
        provenance = _required(source_provenance, "source_provenance")
        if any(isinstance(v, bool) or not isinstance(v, int) or v < 0
               for v in (home_goals, away_goals)):
            raise ValueError("full-time goals must be non-negative integers")
        settled = _utc_timestamp(settled_at_utc, "settled_at_utc")
        retrieved = _utc_timestamp(retrieved_at_utc, "retrieved_at_utc")
        settled_dt = datetime.fromisoformat(settled.replace("Z", "+00:00"))
        retrieved_dt = datetime.fromisoformat(retrieved.replace("Z", "+00:00"))
        if retrieved_dt < settled_dt:
            raise ValueError("retrieved_at_utc cannot precede settled_at_utc")
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                row = self._db.execute(
                    """SELECT market_id, candidate_id, payload_json
                       FROM published_forecasts WHERE account_id = ? AND forecast_id = ?""",
                    (account, forecast),
                ).fetchone()
                if row is None:
                    raise KeyError("no published forecast exists for this account and forecast_id")
                if row["market_id"] != "over_2_5":
                    raise ValueError("this settlement adapter currently supports Over 2.5 forecasts only")
                payload = {
                    "settlement_id": settlement, "account_id": account,
                    "forecast_id": forecast, "market_id": row["market_id"],
                    "candidate_id": row["candidate_id"], "home_goals": home_goals,
                    "away_goals": away_goals,
                    "outcome": int(home_goals + away_goals >= 3),
                    "source_provenance": provenance, "settled_at_utc": settled,
                    "retrieved_at_utc": retrieved,
                }
                encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
                existing = self._db.execute(
                    """SELECT settlement_id, payload_json FROM verified_settlement_audit
                       WHERE account_id = ? AND forecast_id = ?""",
                    (account, forecast),
                ).fetchone()
                if existing is not None:
                    if existing["payload_json"] != encoded:
                        raise ValueError("forecast already has a conflicting settlement audit record")
                    self._db.execute("COMMIT")
                    return {"settlement_id": existing["settlement_id"], "status": "existing_settlement_reused"}
                self._db.execute(
                    """INSERT INTO verified_settlement_audit
                       (settlement_id, account_id, forecast_id, market_id, candidate_id,
                        home_goals, away_goals, outcome, source_provenance,
                        settled_at_utc, retrieved_at_utc, payload_json)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (settlement, account, forecast, row["market_id"], row["candidate_id"],
                     home_goals, away_goals, payload["outcome"], provenance, settled,
                     retrieved, encoded),
                )
                self._db.execute("COMMIT")
                return {"settlement_id": settlement, "status": "settlement_recorded"}
            except Exception:
                self._db.execute("ROLLBACK")
                raise

    def list_verified_settlements_for_account(
        self, account_id: str, market_id: str, candidate_id: str,
    ) -> list[dict[str, Any]]:
        account = _required(account_id, "account_id")
        market = _required(market_id, "market_id")
        candidate = _required(candidate_id, "candidate_id")
        with self._lock:
            rows = self._db.execute(
                """SELECT settlement_id, forecast_id, home_goals, away_goals, outcome,
                          source_provenance, settled_at_utc, retrieved_at_utc
                   FROM verified_settlement_audit
                   WHERE account_id = ? AND market_id = ? AND candidate_id = ?
                   ORDER BY settled_at_utc, settlement_id""",
                (account, market, candidate),
            ).fetchall()
        return [dict(row) for row in rows]

    def record_fixture_binding(
        self, account_id: str, forecast_id: str, *,
        canonical_match_id: str, competition: str, home_team: str,
        away_team: str, kickoff_utc: str, mapping_provenance: str,
        reviewed_by: str, bound_at_utc: str,
    ) -> dict[str, str]:
        """Bind an account-owned forecast to one reviewed canonical fixture.

        The binding is append-only and must be recorded no earlier than
        publication. This records reviewed mapping provenance; it does not
        itself authenticate the reviewer or prove provider fixture identity.
        """
        account = _required(account_id, "account_id")
        forecast = _required(forecast_id, "forecast_id")
        values = {
            "canonical_match_id": _required(canonical_match_id, "canonical_match_id"),
            "competition": _required(competition, "competition"),
            "home_team": _required(home_team, "home_team"),
            "away_team": _required(away_team, "away_team"),
            "kickoff_utc": _utc_timestamp(kickoff_utc, "kickoff_utc"),
            "mapping_provenance": _required(mapping_provenance, "mapping_provenance"),
            "reviewed_by": _required(reviewed_by, "reviewed_by"),
            "bound_at_utc": _utc_timestamp(bound_at_utc, "bound_at_utc"),
        }
        if values["home_team"].casefold() == values["away_team"].casefold():
            raise ValueError("home_team and away_team must be different")
        import hashlib
        encoded = json.dumps(
            {"account_id": account, "forecast_id": forecast, **values},
            sort_keys=True, separators=(",", ":"), allow_nan=False,
        )
        fingerprint = "sha256:" + hashlib.sha256(encoded.encode("utf-8")).hexdigest()
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                publication = self._db.execute(
                    """SELECT published_at_utc FROM published_forecasts
                       WHERE account_id = ? AND forecast_id = ?""",
                    (account, forecast),
                ).fetchone()
                if publication is None:
                    raise KeyError("no published forecast exists for this account and forecast_id")
                if values["bound_at_utc"] < publication["published_at_utc"]:
                    raise ValueError("bound_at_utc cannot precede forecast publication")
                existing = self._db.execute(
                    """SELECT binding_fingerprint FROM account_forecast_fixture_bindings
                       WHERE account_id = ? AND forecast_id = ?""",
                    (account, forecast),
                ).fetchone()
                if existing is not None:
                    if existing["binding_fingerprint"] != fingerprint:
                        raise ValueError("forecast already has a conflicting fixture binding")
                    self._db.execute("COMMIT")
                    return {"forecast_id": forecast, "binding_fingerprint": fingerprint,
                            "status": "existing_binding_reused"}
                self._db.execute(
                    """INSERT INTO account_forecast_fixture_bindings
                       (account_id, forecast_id, canonical_match_id, competition,
                        home_team, away_team, kickoff_utc, mapping_provenance,
                        reviewed_by, bound_at_utc, binding_fingerprint)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (account, forecast, values["canonical_match_id"], values["competition"],
                     values["home_team"], values["away_team"], values["kickoff_utc"],
                     values["mapping_provenance"], values["reviewed_by"],
                     values["bound_at_utc"], fingerprint),
                )
                self._db.execute("COMMIT")
                return {"forecast_id": forecast, "binding_fingerprint": fingerprint,
                        "status": "fixture_binding_recorded"}
            except Exception:
                self._db.execute("ROLLBACK")
                raise

    def get_fixture_binding_for_account(
        self, account_id: str, forecast_id: str,
    ) -> dict[str, str] | None:
        account = _required(account_id, "account_id")
        forecast = _required(forecast_id, "forecast_id")
        with self._lock:
            row = self._db.execute(
                """SELECT account_id, forecast_id, canonical_match_id, competition,
                          home_team, away_team, kickoff_utc, mapping_provenance,
                          reviewed_by, bound_at_utc, binding_fingerprint
                   FROM account_forecast_fixture_bindings
                   WHERE account_id = ? AND forecast_id = ?""",
                (account, forecast),
            ).fetchone()
        return dict(row) if row is not None else None
