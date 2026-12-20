"""Account-isolated append-only forecast and verified-settlement ledger."""
from __future__ import annotations

import base64
import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from typing import Any

from omegaplus_engine.data.result_evidence import VerifiedResultPayload


class AccountScopedForecastLedger:
    """SQLite ledger whose primary keys and every read are account-scoped."""

    def __init__(self, database: str = ":memory:") -> None:
        self._db = sqlite3.connect(database)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys = ON")
        self._db.executescript("""
        CREATE TABLE IF NOT EXISTS published_forecasts (
            account_id TEXT NOT NULL,
            market_id TEXT NOT NULL,
            candidate_id TEXT NOT NULL,
            forecast_id TEXT NOT NULL,
            published_at_utc TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            payload_sha256 TEXT NOT NULL,
            PRIMARY KEY (account_id, forecast_id)
        );
        CREATE TRIGGER IF NOT EXISTS published_forecasts_no_update
        BEFORE UPDATE ON published_forecasts BEGIN
            SELECT RAISE(ABORT, 'published forecast is immutable');
        END;
        CREATE TRIGGER IF NOT EXISTS published_forecasts_no_delete
        BEFORE DELETE ON published_forecasts BEGIN
            SELECT RAISE(ABORT, 'published forecast is immutable');
        END;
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
            PRIMARY KEY (account_id, forecast_id),
            FOREIGN KEY (account_id, forecast_id)
                REFERENCES published_forecasts(account_id, forecast_id)
        );
        CREATE TRIGGER IF NOT EXISTS fixture_bindings_no_update
        BEFORE UPDATE ON fixture_bindings BEGIN
            SELECT RAISE(ABORT, 'reviewed fixture binding is immutable');
        END;
        CREATE TRIGGER IF NOT EXISTS fixture_bindings_no_delete
        BEFORE DELETE ON fixture_bindings BEGIN
            SELECT RAISE(ABORT, 'reviewed fixture binding is immutable');
        END;
        CREATE TABLE IF NOT EXISTS verified_settlements (
            account_id TEXT NOT NULL,
            settlement_id TEXT NOT NULL,
            forecast_id TEXT NOT NULL,
            market_id TEXT NOT NULL,
            candidate_id TEXT NOT NULL,
            canonical_match_id TEXT NOT NULL,
            home_goals INTEGER NOT NULL,
            away_goals INTEGER NOT NULL,
            outcome INTEGER NOT NULL CHECK(outcome IN (0,1)),
            settled_at_utc TEXT NOT NULL,
            source_provenance TEXT NOT NULL,
            PRIMARY KEY (account_id, settlement_id),
            UNIQUE (account_id, forecast_id),
            FOREIGN KEY (account_id, forecast_id)
                REFERENCES published_forecasts(account_id, forecast_id)
        );
        CREATE TABLE IF NOT EXISTS settlement_provider_evidence (
            account_id TEXT NOT NULL,
            settlement_id TEXT NOT NULL,
            source_id TEXT NOT NULL,
            key_id TEXT NOT NULL,
            signed_timestamp TEXT NOT NULL,
            signature_hex TEXT NOT NULL,
            raw_body BLOB NOT NULL,
            raw_body_sha256 TEXT NOT NULL,
            verified_at_utc TEXT NOT NULL,
            PRIMARY KEY (account_id, settlement_id, source_id),
            FOREIGN KEY (account_id, settlement_id)
                REFERENCES verified_settlements(account_id, settlement_id)
        );
        CREATE TRIGGER IF NOT EXISTS settlement_provider_evidence_no_update
        BEFORE UPDATE ON settlement_provider_evidence BEGIN
            SELECT RAISE(ABORT, 'settlement provider evidence is immutable');
        END;
        CREATE TRIGGER IF NOT EXISTS settlement_provider_evidence_no_delete
        BEFORE DELETE ON settlement_provider_evidence BEGIN
            SELECT RAISE(ABORT, 'settlement provider evidence is immutable');
        END;
        CREATE TRIGGER IF NOT EXISTS verified_settlements_no_update
        BEFORE UPDATE ON verified_settlements BEGIN
            SELECT RAISE(ABORT, 'verified settlement is immutable');
        END;
        CREATE TRIGGER IF NOT EXISTS verified_settlements_no_delete
        BEFORE DELETE ON verified_settlements BEGIN
            SELECT RAISE(ABORT, 'verified settlement is immutable');
        END;
        """)
        self._db.commit()

    @staticmethod
    def _required(value: str, field: str) -> str:
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{field} must be non-empty")
        return value.strip()

    @staticmethod
    def _utc_timestamp(value: str, field: str) -> datetime:
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError(f"{field} must be an ISO-8601 timestamp") from exc
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise ValueError(f"{field} must be timezone-aware")
        return parsed.astimezone(timezone.utc)

    def record_published_forecast(
        self, account_id: str, market_id: str, candidate_id: str,
        forecast_id: str, published_at_utc: str, payload: dict[str, Any],
    ) -> dict[str, str]:
        account_id = self._required(account_id, "account_id")
        market_id = self._required(market_id, "market_id")
        candidate_id = self._required(candidate_id, "candidate_id")
        forecast_id = self._required(forecast_id, "forecast_id")
        published_at_utc = self._required(published_at_utc, "published_at_utc")
        if not isinstance(payload, dict):
            raise ValueError("payload must be a dictionary")
        encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
        digest = hashlib.sha256(encoded.encode()).hexdigest()
        existing = self._db.execute(
            "SELECT market_id,candidate_id,published_at_utc,payload_sha256 FROM published_forecasts WHERE account_id=? AND forecast_id=?",
            (account_id, forecast_id),
        ).fetchone()
        if existing:
            if (existing["market_id"], existing["candidate_id"], existing["published_at_utc"], existing["payload_sha256"]) != (market_id, candidate_id, published_at_utc, digest):
                raise ValueError("conflicting reuse of published forecast identifier")
            return {"status": "existing_forecast_reused", "forecast_id": forecast_id}
        self._db.execute(
            "INSERT INTO published_forecasts VALUES (?,?,?,?,?,?,?)",
            (account_id, market_id, candidate_id, forecast_id, published_at_utc, encoded, digest),
        )
        self._db.commit()
        return {"status": "forecast_recorded", "forecast_id": forecast_id}

    def list_forecasts_page_for_account(
        self, account_id: str, market_id: str, candidate_id: str,
        *, limit: int = 50, cursor: str | None = None,
    ) -> dict[str, Any]:
        account_id = self._required(account_id, "account_id")
        market_id = self._required(market_id, "market_id")
        candidate_id = self._required(candidate_id, "candidate_id")
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
            raise ValueError("limit must be an integer between 1 and 100")
        after = None
        if cursor is not None:
            try:
                decoded = json.loads(base64.urlsafe_b64decode(cursor.encode() + b"=" * (-len(cursor) % 4)))
                if set(decoded) != {"account_id", "forecast_id"} or not all(isinstance(v, str) for v in decoded.values()):
                    raise ValueError
                if decoded["account_id"] != account_id:
                    raise ValueError("cursor does not belong to this account")
                after = decoded["forecast_id"]
            except ValueError as exc:
                if "does not belong" in str(exc):
                    raise
                raise ValueError("invalid cursor") from exc
            except Exception as exc:
                raise ValueError("invalid cursor") from exc
        sql = "SELECT * FROM published_forecasts WHERE account_id=? AND market_id=? AND candidate_id=?"
        args: list[Any] = [account_id, market_id, candidate_id]
        if after is not None:
            sql += " AND forecast_id > ?"
            args.append(after)
        sql += " ORDER BY forecast_id LIMIT ?"
        args.append(limit + 1)
        rows = self._db.execute(sql, args).fetchall()
        has_more = len(rows) > limit
        rows = rows[:limit]
        items = []
        for row in rows:
            item = dict(row)
            item.update(json.loads(item.pop("payload_json")))
            items.append(item)
        next_cursor = None
        if has_more and rows:
            token = json.dumps({"account_id": account_id, "forecast_id": rows[-1]["forecast_id"]}, separators=(",", ":")).encode()
            next_cursor = base64.urlsafe_b64encode(token).decode().rstrip("=")
        return {"items": items, "has_more": has_more, "next_cursor": next_cursor}

    def record_fixture_binding(
        self, account_id: str, forecast_id: str, *, canonical_match_id: str,
        competition: str, home_team: str, away_team: str, kickoff_utc: str,
        mapping_provenance: str, reviewed_by: str, bound_at_utc: str,
    ) -> None:
        values = [self._required(v, n) for v, n in (
            (account_id,"account_id"),(forecast_id,"forecast_id"),
            (canonical_match_id,"canonical_match_id"),(competition,"competition"),
            (home_team,"home_team"),(away_team,"away_team"),(kickoff_utc,"kickoff_utc"),
            (mapping_provenance,"mapping_provenance"),(reviewed_by,"reviewed_by"),
            (bound_at_utc,"bound_at_utc"))]
        kickoff = self._utc_timestamp(values[6], "kickoff_utc")
        bound_at = self._utc_timestamp(values[9], "bound_at_utc")
        if bound_at > kickoff:
            raise ValueError("reviewed fixture binding must be recorded no later than kickoff")
        forecast = self.get_published_forecast_for_account(values[0], values[1])
        if forecast is None:
            raise ValueError("fixture binding forecast does not belong to this account")
        self._db.execute(
            "INSERT INTO fixture_bindings VALUES (?,?,?,?,?,?,?,?,?,?)", values
        )
        self._db.commit()

    def get_published_forecast_for_account(self, account_id: str, forecast_id: str):
        """Return one forecast only within its owning account scope."""
        account_id = self._required(account_id, "account_id")
        forecast_id = self._required(forecast_id, "forecast_id")
        row = self._db.execute(
            "SELECT * FROM published_forecasts WHERE account_id=? AND forecast_id=?",
            (account_id, forecast_id),
        ).fetchone()
        if row is None:
            return None
        item = dict(row)
        item["payload"] = json.loads(item.pop("payload_json"))
        return item

    def get_fixture_binding_for_account(self, account_id: str, forecast_id: str):
        row = self._db.execute(
            "SELECT * FROM fixture_bindings WHERE account_id=? AND forecast_id=?",
            (account_id, forecast_id),
        ).fetchone()
        return dict(row) if row else None

    def record_verified_settlement(
        self, *, account_id: str, settlement_id: str, forecast_id: str,
        market_id: str, candidate_id: str, canonical_match_id: str,
        home_goals: int, away_goals: int, outcome: int, settled_at_utc: str,
        source_provenance: dict[str, Any],
        authenticated_evidence: tuple[Any, ...] | None = None,
    ) -> None:
        if not authenticated_evidence:
            raise PermissionError("settlement requires verifier-issued provider evidence")
        if not isinstance(authenticated_evidence, tuple):
            raise PermissionError("authenticated evidence must be an immutable tuple")
        for envelope in authenticated_evidence:
            if type(envelope) is not VerifiedResultPayload or not envelope.has_valid_verification_seal():
                raise PermissionError("settlement contains invalid authenticated provider evidence")
        if len({x.source_id for x in authenticated_evidence}) != len(authenticated_evidence):
            raise PermissionError("settlement provider evidence contains duplicate sources")
        account_id = self._required(account_id, "account_id")
        settlement_id = self._required(settlement_id, "settlement_id")
        forecast_id = self._required(forecast_id, "forecast_id")
        market_id = self._required(market_id, "market_id")
        candidate_id = self._required(candidate_id, "candidate_id")
        canonical_match_id = self._required(canonical_match_id, "canonical_match_id")
        settled_at_utc = self._required(settled_at_utc, "settled_at_utc")
        if market_id != "over_2_5":
            raise ValueError("verified settlement only supports over_2_5")
        for name, value in (("home_goals", home_goals), ("away_goals", away_goals)):
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"{name} must be a non-negative integer")
        expected_outcome = int(home_goals + away_goals >= 3)
        if isinstance(outcome, bool) or not isinstance(outcome, int) or outcome != expected_outcome:
            raise ValueError("settlement outcome does not match the Over 2.5 score")
        if not isinstance(source_provenance, dict) or not source_provenance:
            raise ValueError("source_provenance must be a non-empty dictionary")
        forecast = self.get_published_forecast_for_account(account_id, forecast_id)
        if forecast is None:
            raise ValueError("forecast does not belong to the requested account")
        if (forecast["market_id"], forecast["candidate_id"]) != (market_id, candidate_id):
            raise ValueError("settlement market or candidate does not match published forecast")
        binding = self.get_fixture_binding_for_account(account_id, forecast_id)
        if not binding or binding["canonical_match_id"] != canonical_match_id:
            raise ValueError("settlement fixture does not match reviewed account binding")
        settled_at = self._utc_timestamp(settled_at_utc, "settled_at_utc")
        kickoff = self._utc_timestamp(binding["kickoff_utc"], "kickoff_utc")
        if settled_at < kickoff:
            raise ValueError("settlement timestamp cannot precede fixture kickoff")
        provenance_json = json.dumps(source_provenance, sort_keys=True, separators=(",", ":"), allow_nan=False)
        values = (
            account_id, settlement_id, forecast_id, market_id, candidate_id,
            canonical_match_id, home_goals, away_goals, expected_outcome, settled_at_utc,
            provenance_json,
        )
        existing = self._db.execute(
            "SELECT * FROM verified_settlements WHERE account_id=? AND settlement_id=?",
            (account_id, settlement_id),
        ).fetchone()
        if existing is not None:
            existing_values = tuple(existing[key] for key in (
                "account_id", "settlement_id", "forecast_id", "market_id", "candidate_id",
                "canonical_match_id", "home_goals", "away_goals", "outcome",
                "settled_at_utc", "source_provenance",
            ))
            if existing_values != values:
                raise ValueError("conflicting reuse of verified settlement identifier")
            stored_evidence = self._db.execute(
                """SELECT source_id,key_id,signed_timestamp,signature_hex,raw_body,
                          raw_body_sha256,verified_at_utc
                   FROM settlement_provider_evidence
                   WHERE account_id=? AND settlement_id=? ORDER BY source_id""",
                (account_id, settlement_id),
            ).fetchall()
            expected_evidence = sorted(
                (
                    envelope.source_id, envelope.key_id, envelope.timestamp,
                    envelope.signature_hex, envelope.raw_body, envelope.sha256,
                    envelope.verified_at_utc.astimezone(timezone.utc).isoformat(),
                )
                for envelope in authenticated_evidence
            )
            actual_evidence = [
                (
                    item["source_id"], item["key_id"], item["signed_timestamp"],
                    item["signature_hex"], bytes(item["raw_body"]),
                    item["raw_body_sha256"], item["verified_at_utc"],
                )
                for item in stored_evidence
            ]
            if actual_evidence != expected_evidence:
                raise PermissionError(
                    "existing settlement does not have the same complete authenticated provider evidence"
                )
            return {"status": "existing_settlement_reused", "settlement_id": settlement_id}
        self._db.execute("BEGIN IMMEDIATE")
        try:
            self._db.execute(
                "INSERT INTO verified_settlements VALUES (?,?,?,?,?,?,?,?,?,?,?)", values
            )
            for envelope in authenticated_evidence:
                self._db.execute(
                    """INSERT INTO settlement_provider_evidence
                    (account_id,settlement_id,source_id,key_id,signed_timestamp,
                     signature_hex,raw_body,raw_body_sha256,verified_at_utc)
                    VALUES (?,?,?,?,?,?,?,?,?)""",
                    (account_id, settlement_id, envelope.source_id, envelope.key_id,
                     envelope.timestamp, envelope.signature_hex, sqlite3.Binary(envelope.raw_body),
                     envelope.sha256, envelope.verified_at_utc.astimezone(timezone.utc).isoformat()),
                )
            self._db.commit()
        except Exception:
            self._db.rollback()
            raise
        return {"status": "settlement_recorded", "settlement_id": settlement_id}

    def list_verified_settlements_for_account(self, account_id: str, market_id: str, candidate_id: str):
        rows = self._db.execute(
            "SELECT * FROM verified_settlements WHERE account_id=? AND market_id=? AND candidate_id=? ORDER BY settlement_id",
            (account_id, market_id, candidate_id),
        ).fetchall()
        return [dict(row) for row in rows]


    def list_settlement_provider_evidence(self, account_id: str, settlement_id: str):
        """Return immutable raw provider evidence scoped to one account settlement."""
        account_id = self._required(account_id, "account_id")
        settlement_id = self._required(settlement_id, "settlement_id")
        rows = self._db.execute(
            """SELECT source_id,key_id,signed_timestamp,signature_hex,raw_body,
                      raw_body_sha256,verified_at_utc
               FROM settlement_provider_evidence
               WHERE account_id=? AND settlement_id=? ORDER BY source_id""",
            (account_id, settlement_id),
        ).fetchall()
        return [dict(row) for row in rows]

    def close(self) -> None:
        self._db.close()
