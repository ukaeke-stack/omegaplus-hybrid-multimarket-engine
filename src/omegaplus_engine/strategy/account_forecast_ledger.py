"""Account-isolated append-only forecast and verified-settlement ledger."""
from __future__ import annotations

import base64
import hashlib
import json
import sqlite3
from typing import Any

from omegaplus_engine.sports.catalog import SPORTS
from omegaplus_engine.markets.compatibility import require_research_eligible_market


class AccountScopedForecastLedger:
    """SQLite ledger whose primary keys and every read are account-scoped."""

    def __init__(self, database: str = ":memory:") -> None:
        self._db = sqlite3.connect(database)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys = ON")
        self._db.executescript("""
        CREATE TABLE IF NOT EXISTS published_forecasts (
            account_id TEXT NOT NULL,
            sport_id TEXT,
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
            sport_id TEXT,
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
            sport_id TEXT,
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
        CREATE TRIGGER IF NOT EXISTS verified_settlements_no_update
        BEFORE UPDATE ON verified_settlements BEGIN
            SELECT RAISE(ABORT, 'verified settlement is immutable');
        END;
        CREATE TRIGGER IF NOT EXISTS verified_settlements_no_delete
        BEFORE DELETE ON verified_settlements BEGIN
            SELECT RAISE(ABORT, 'verified settlement is immutable');
        END;
        """)
        # Additive migration: historical rows remain NULL and are never inferred.
        # New writes are required to use a registered sport identifier.
        for table in ("published_forecasts", "fixture_bindings", "verified_settlements"):
            columns = {row["name"] for row in self._db.execute(
                f"PRAGMA table_info({table})"
            ).fetchall()}
            if "sport_id" not in columns:
                self._db.execute(f"ALTER TABLE {table} ADD COLUMN sport_id TEXT")
        self._db.executescript("""
        CREATE UNIQUE INDEX IF NOT EXISTS idx_published_forecasts_account_sport_forecast
            ON published_forecasts(account_id, sport_id, forecast_id);
        CREATE INDEX IF NOT EXISTS idx_fixture_bindings_account_sport_forecast
            ON fixture_bindings(account_id, sport_id, forecast_id);
        CREATE INDEX IF NOT EXISTS idx_verified_settlements_account_sport_forecast
            ON verified_settlements(account_id, sport_id, forecast_id);
        """)
        self._db.execute("""
            CREATE TABLE IF NOT EXISTS registered_sports (
                sport_id TEXT PRIMARY KEY
            )
        """)
        self._db.executemany(
            "INSERT OR IGNORE INTO registered_sports (sport_id) VALUES (?)",
            [(item.sport_id,) for item in SPORTS.list()],
        )
        self._db.executescript("""
        CREATE TRIGGER IF NOT EXISTS published_forecasts_sport_registered
        BEFORE INSERT ON published_forecasts
        WHEN NEW.sport_id IS NULL OR NOT EXISTS (
            SELECT 1 FROM registered_sports r WHERE r.sport_id=NEW.sport_id
        )
        BEGIN
            SELECT RAISE(ABORT, 'published forecast sport_id must be registered');
        END;
        CREATE TRIGGER IF NOT EXISTS fixture_bindings_sport_matches_forecast
        BEFORE INSERT ON fixture_bindings
        WHEN NEW.sport_id IS NULL OR NOT EXISTS (
            SELECT 1 FROM published_forecasts f
            WHERE f.account_id=NEW.account_id
              AND f.forecast_id=NEW.forecast_id
              AND f.sport_id=NEW.sport_id
        )
        BEGIN
            SELECT RAISE(ABORT, 'fixture binding sport_id must match its published forecast');
        END;
        CREATE TRIGGER IF NOT EXISTS verified_settlements_sport_matches_forecast
        BEFORE INSERT ON verified_settlements
        WHEN NEW.sport_id IS NULL OR NOT EXISTS (
            SELECT 1 FROM published_forecasts f
            WHERE f.account_id=NEW.account_id
              AND f.forecast_id=NEW.forecast_id
              AND f.sport_id=NEW.sport_id
        )
        BEGIN
            SELECT RAISE(ABORT, 'settlement sport_id must match its published forecast');
        END;
        CREATE TRIGGER IF NOT EXISTS verified_settlements_sport_matches_binding
        BEFORE INSERT ON verified_settlements
        WHEN NEW.sport_id IS NULL OR NOT EXISTS (
            SELECT 1 FROM fixture_bindings b
            WHERE b.account_id=NEW.account_id
              AND b.forecast_id=NEW.forecast_id
              AND b.sport_id=NEW.sport_id
        )
        BEGIN
            SELECT RAISE(ABORT, 'settlement sport_id must match its reviewed fixture binding');
        END;
        """)
        self._migrate_composite_sport_identity()
        self._db.commit()

    def _migrate_composite_sport_identity(self) -> None:
        """Rebuild ledger keys to include sport while preserving legacy NULL rows."""
        forecast_pk = [
            row["name"] for row in sorted(
                (row for row in self._db.execute(
                    "PRAGMA table_info(published_forecasts)"
                ).fetchall() if row["pk"]),
                key=lambda row: row["pk"],
            )
        ]
        if forecast_pk == ["account_id", "sport_id", "forecast_id"]:
            return

        self._db.execute("PRAGMA foreign_keys = OFF")
        try:
            self._db.executescript("""
            BEGIN;
            ALTER TABLE verified_settlements RENAME TO verified_settlements_legacy_scope;
            ALTER TABLE fixture_bindings RENAME TO fixture_bindings_legacy_scope;
            ALTER TABLE published_forecasts RENAME TO published_forecasts_legacy_scope;

            CREATE TABLE published_forecasts (
                account_id TEXT NOT NULL,
                sport_id TEXT,
                market_id TEXT NOT NULL,
                candidate_id TEXT NOT NULL,
                forecast_id TEXT NOT NULL,
                published_at_utc TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                payload_sha256 TEXT NOT NULL,
                PRIMARY KEY (account_id, sport_id, forecast_id)
            );
            INSERT INTO published_forecasts
            SELECT account_id, sport_id, market_id, candidate_id, forecast_id,
                   published_at_utc, payload_json, payload_sha256
            FROM published_forecasts_legacy_scope;
            CREATE UNIQUE INDEX idx_published_forecasts_legacy_identity
                ON published_forecasts(account_id, forecast_id)
                WHERE sport_id IS NULL;
            CREATE INDEX idx_published_forecasts_account_sport_market_candidate
                ON published_forecasts(account_id, sport_id, market_id, candidate_id, forecast_id);

            CREATE TABLE fixture_bindings (
                account_id TEXT NOT NULL,
                sport_id TEXT,
                forecast_id TEXT NOT NULL,
                canonical_match_id TEXT NOT NULL,
                competition TEXT NOT NULL,
                home_team TEXT NOT NULL,
                away_team TEXT NOT NULL,
                kickoff_utc TEXT NOT NULL,
                mapping_provenance TEXT NOT NULL,
                reviewed_by TEXT NOT NULL,
                bound_at_utc TEXT NOT NULL,
                PRIMARY KEY (account_id, sport_id, forecast_id),
                FOREIGN KEY (account_id, sport_id, forecast_id)
                    REFERENCES published_forecasts(account_id, sport_id, forecast_id)
            );
            INSERT INTO fixture_bindings
            SELECT account_id, sport_id, forecast_id, canonical_match_id,
                   competition, home_team, away_team, kickoff_utc,
                   mapping_provenance, reviewed_by, bound_at_utc
            FROM fixture_bindings_legacy_scope;
            CREATE UNIQUE INDEX idx_fixture_bindings_legacy_identity
                ON fixture_bindings(account_id, forecast_id)
                WHERE sport_id IS NULL;

            CREATE TABLE verified_settlements (
                account_id TEXT NOT NULL,
                sport_id TEXT,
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
                PRIMARY KEY (account_id, sport_id, settlement_id),
                UNIQUE (account_id, sport_id, forecast_id),
                FOREIGN KEY (account_id, sport_id, forecast_id)
                    REFERENCES published_forecasts(account_id, sport_id, forecast_id)
            );
            INSERT INTO verified_settlements
            SELECT account_id, sport_id, settlement_id, forecast_id, market_id,
                   candidate_id, canonical_match_id, home_goals, away_goals,
                   outcome, settled_at_utc, source_provenance
            FROM verified_settlements_legacy_scope;
            CREATE UNIQUE INDEX idx_verified_settlements_legacy_id
                ON verified_settlements(account_id, settlement_id)
                WHERE sport_id IS NULL;
            CREATE UNIQUE INDEX idx_verified_settlements_legacy_forecast
                ON verified_settlements(account_id, forecast_id)
                WHERE sport_id IS NULL;

            DROP TABLE verified_settlements_legacy_scope;
            DROP TABLE fixture_bindings_legacy_scope;
            DROP TABLE published_forecasts_legacy_scope;
            CREATE INDEX idx_published_forecasts_account_sport_forecast
                ON published_forecasts(account_id, sport_id, forecast_id);
            CREATE INDEX idx_fixture_bindings_account_sport_forecast
                ON fixture_bindings(account_id, sport_id, forecast_id);
            CREATE INDEX idx_verified_settlements_account_sport_forecast
                ON verified_settlements(account_id, sport_id, forecast_id);
            COMMIT;
            """)
        finally:
            self._db.execute("PRAGMA foreign_keys = ON")

        self._db.executescript("""
        CREATE TRIGGER published_forecasts_no_update
        BEFORE UPDATE ON published_forecasts BEGIN
            SELECT RAISE(ABORT, 'published forecast is immutable');
        END;
        CREATE TRIGGER published_forecasts_no_delete
        BEFORE DELETE ON published_forecasts BEGIN
            SELECT RAISE(ABORT, 'published forecast is immutable');
        END;
        CREATE TRIGGER fixture_bindings_no_update
        BEFORE UPDATE ON fixture_bindings BEGIN
            SELECT RAISE(ABORT, 'reviewed fixture binding is immutable');
        END;
        CREATE TRIGGER fixture_bindings_no_delete
        BEFORE DELETE ON fixture_bindings BEGIN
            SELECT RAISE(ABORT, 'reviewed fixture binding is immutable');
        END;
        CREATE TRIGGER verified_settlements_no_update
        BEFORE UPDATE ON verified_settlements BEGIN
            SELECT RAISE(ABORT, 'verified settlement is immutable');
        END;
        CREATE TRIGGER verified_settlements_no_delete
        BEFORE DELETE ON verified_settlements BEGIN
            SELECT RAISE(ABORT, 'verified settlement is immutable');
        END;
        CREATE TRIGGER published_forecasts_sport_registered
        BEFORE INSERT ON published_forecasts
        WHEN NEW.sport_id IS NULL OR NOT EXISTS (
            SELECT 1 FROM registered_sports r WHERE r.sport_id=NEW.sport_id
        )
        BEGIN
            SELECT RAISE(ABORT, 'published forecast sport_id must be registered');
        END;
        CREATE TRIGGER fixture_bindings_sport_matches_forecast
        BEFORE INSERT ON fixture_bindings
        WHEN NEW.sport_id IS NULL OR NOT EXISTS (
            SELECT 1 FROM published_forecasts f
            WHERE f.account_id=NEW.account_id
              AND f.forecast_id=NEW.forecast_id AND f.sport_id=NEW.sport_id
        )
        BEGIN
            SELECT RAISE(ABORT, 'fixture binding sport_id must match its published forecast');
        END;
        CREATE TRIGGER verified_settlements_sport_matches_forecast
        BEFORE INSERT ON verified_settlements
        WHEN NEW.sport_id IS NULL OR NOT EXISTS (
            SELECT 1 FROM published_forecasts f
            WHERE f.account_id=NEW.account_id
              AND f.forecast_id=NEW.forecast_id AND f.sport_id=NEW.sport_id
        )
        BEGIN
            SELECT RAISE(ABORT, 'settlement sport_id must match its published forecast');
        END;
        CREATE TRIGGER verified_settlements_sport_matches_binding
        BEFORE INSERT ON verified_settlements
        WHEN NEW.sport_id IS NULL OR NOT EXISTS (
            SELECT 1 FROM fixture_bindings b
            WHERE b.account_id=NEW.account_id
              AND b.forecast_id=NEW.forecast_id AND b.sport_id=NEW.sport_id
        )
        BEGIN
            SELECT RAISE(ABORT, 'settlement sport_id must match its reviewed fixture binding');
        END;
        """)

    def sport_scope_audit(self) -> dict[str, Any]:
        """Report explicit, unresolved and unknown sport scopes without changing rows."""
        known = {item.sport_id for item in SPORTS.list()}
        report: dict[str, Any] = {"known_sport_ids": sorted(known), "tables": {}}
        for table in ("published_forecasts", "fixture_bindings", "verified_settlements"):
            rows = self._db.execute(
                f"SELECT sport_id, COUNT(*) AS row_count FROM {table} "
                "GROUP BY sport_id ORDER BY sport_id"
            ).fetchall()
            unresolved = sum(int(row["row_count"]) for row in rows if row["sport_id"] is None or not str(row["sport_id"]).strip())
            unknown = {
                str(row["sport_id"]): int(row["row_count"])
                for row in rows
                if row["sport_id"] is not None and str(row["sport_id"]).strip()
                and str(row["sport_id"]) not in known
            }
            scoped = sum(int(row["row_count"]) for row in rows if row["sport_id"] in known)
            report["tables"][table] = {
                "total_rows": sum(int(row["row_count"]) for row in rows),
                "explicit_registered_rows": scoped,
                "unresolved_rows": unresolved,
                "unknown_sport_rows": unknown,
            }
        mismatch_queries = {
            "fixture_binding_vs_forecast": """
                SELECT COUNT(*) FROM fixture_bindings b
                WHERE NOT EXISTS (
                    SELECT 1 FROM published_forecasts f
                    WHERE f.account_id=b.account_id
                      AND f.forecast_id=b.forecast_id
                      AND f.sport_id IS b.sport_id
                )
            """,
            "settlement_vs_forecast": """
                SELECT COUNT(*) FROM verified_settlements s
                WHERE NOT EXISTS (
                    SELECT 1 FROM published_forecasts f
                    WHERE f.account_id=s.account_id
                      AND f.forecast_id=s.forecast_id
                      AND f.sport_id IS s.sport_id
                )
            """,
            "settlement_vs_binding": """
                SELECT COUNT(*) FROM verified_settlements s
                WHERE NOT EXISTS (
                    SELECT 1 FROM fixture_bindings b
                    WHERE b.account_id=s.account_id
                      AND b.forecast_id=s.forecast_id
                      AND b.sport_id IS s.sport_id
                )
            """,
        }
        report["cross_table_scope_mismatches"] = {
            name: int(self._db.execute(query).fetchone()[0])
            for name, query in mismatch_queries.items()
        }
        report["release_ready"] = (
            all(
                item["unresolved_rows"] == 0 and not item["unknown_sport_rows"]
                for item in report["tables"].values()
            )
            and all(value == 0 for value in report["cross_table_scope_mismatches"].values())
        )
        return report

    @staticmethod
    def _required_sport_id(value: str) -> str:
        sport_id = AccountScopedForecastLedger._required(value, "sport_id")
        try:
            SPORTS.get(sport_id)
        except KeyError as exc:
            raise ValueError(f"unknown sport_id: {sport_id}") from exc
        return sport_id

    @staticmethod
    def _required(value: str, field: str) -> str:
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{field} must be non-empty")
        return value.strip()

    def record_published_forecast(
        self, account_id: str, market_id: str, candidate_id: str,
        forecast_id: str, published_at_utc: str, payload: dict[str, Any],
        *, sport_id: str,
    ) -> dict[str, str]:
        account_id = self._required(account_id, "account_id")
        sport_id = self._required_sport_id(sport_id)
        market_id = self._required(market_id, "market_id")
        require_research_eligible_market(sport_id, market_id)
        candidate_id = self._required(candidate_id, "candidate_id")
        forecast_id = self._required(forecast_id, "forecast_id")
        published_at_utc = self._required(published_at_utc, "published_at_utc")
        if not isinstance(payload, dict):
            raise ValueError("payload must be a dictionary")
        encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
        digest = hashlib.sha256(encoded.encode()).hexdigest()
        existing = self._db.execute(
            "SELECT sport_id,market_id,candidate_id,published_at_utc,payload_sha256 FROM published_forecasts WHERE account_id=? AND forecast_id=? AND sport_id=?",
            (account_id, forecast_id, sport_id),
        ).fetchone()
        if existing:
            if (existing["sport_id"], existing["market_id"], existing["candidate_id"], existing["published_at_utc"], existing["payload_sha256"]) != (sport_id, market_id, candidate_id, published_at_utc, digest):
                raise ValueError("conflicting reuse of published forecast identifier")
            return {"status": "existing_forecast_reused", "forecast_id": forecast_id}
        self._db.execute(
            """INSERT INTO published_forecasts
               (account_id, sport_id, market_id, candidate_id, forecast_id,
                published_at_utc, payload_json, payload_sha256)
               VALUES (?,?,?,?,?,?,?,?)""",
            (account_id, sport_id, market_id, candidate_id, forecast_id, published_at_utc, encoded, digest),
        )
        self._db.commit()
        return {"status": "forecast_recorded", "forecast_id": forecast_id}

    def list_forecasts_page_for_account(
        self, account_id: str, market_id: str, candidate_id: str,
        *, limit: int = 50, cursor: str | None = None,
        sport_id: str | None = None,
    ) -> dict[str, Any]:
        account_id = self._required(account_id, "account_id")
        market_id = self._required(market_id, "market_id")
        candidate_id = self._required(candidate_id, "candidate_id")
        if sport_id is not None:
            sport_id = self._required_sport_id(sport_id)
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
            raise ValueError("limit must be an integer between 1 and 100")

        after_sport = None
        after_forecast = None
        if cursor is not None:
            try:
                decoded = json.loads(
                    base64.urlsafe_b64decode(cursor.encode() + b"=" * (-len(cursor) % 4))
                )
                if set(decoded) != {"account_id", "sport_id", "forecast_id"}:
                    raise ValueError
                if decoded["account_id"] != account_id:
                    raise ValueError("cursor does not belong to this account")
                if decoded["sport_id"] is not None and not isinstance(decoded["sport_id"], str):
                    raise ValueError
                if not isinstance(decoded["forecast_id"], str):
                    raise ValueError
                if sport_id is not None and decoded["sport_id"] != sport_id:
                    raise ValueError("cursor does not belong to this sport filter")
                after_sport = decoded["sport_id"]
                after_forecast = decoded["forecast_id"]
            except ValueError as exc:
                if "does not belong" in str(exc):
                    raise
                raise ValueError("invalid cursor") from exc
            except Exception as exc:
                raise ValueError("invalid cursor") from exc

        sql = (
            "SELECT * FROM published_forecasts "
            "WHERE account_id=? AND market_id=? AND candidate_id=?"
        )
        args: list[Any] = [account_id, market_id, candidate_id]
        if sport_id is not None:
            sql += " AND sport_id=?"
            args.append(sport_id)
        if after_forecast is not None:
            if sport_id is not None:
                sql += " AND forecast_id > ?"
                args.append(after_forecast)
            else:
                sql += (
                    " AND (COALESCE(sport_id, '') > ? OR "
                    "(COALESCE(sport_id, '') = ? AND forecast_id > ?))"
                )
                after_key = after_sport or ""
                args.extend((after_key, after_key, after_forecast))
        sql += " ORDER BY COALESCE(sport_id, ''), forecast_id LIMIT ?"
        args.append(limit + 1)
        rows = self._db.execute(sql, args).fetchall()
        has_more = len(rows) > limit
        rows = rows[:limit]
        items = []
        for row in rows:
            item = dict(row)
            payload = json.loads(item.pop("payload_json"))
            # Payload fields are descriptive only; immutable ledger columns win
            # so caller-controlled JSON cannot spoof sport or forecast identity.
            payload.update(item)
            items.append(payload)
        next_cursor = None
        if has_more and rows:
            token = json.dumps(
                {
                    "account_id": account_id,
                    "sport_id": rows[-1]["sport_id"],
                    "forecast_id": rows[-1]["forecast_id"],
                },
                separators=(",", ":"),
            ).encode()
            next_cursor = base64.urlsafe_b64encode(token).decode().rstrip("=")
        return {"items": items, "has_more": has_more, "next_cursor": next_cursor}

    def record_fixture_binding(
        self, account_id: str, forecast_id: str, *, canonical_match_id: str,
        competition: str, home_team: str, away_team: str, kickoff_utc: str,
        mapping_provenance: str, reviewed_by: str, bound_at_utc: str,
        sport_id: str,
    ) -> None:
        sport_id = self._required_sport_id(sport_id)
        values = [self._required(v, n) for v, n in (
            (account_id,"account_id"),(forecast_id,"forecast_id"),
            (canonical_match_id,"canonical_match_id"),(competition,"competition"),
            (home_team,"home_team"),(away_team,"away_team"),(kickoff_utc,"kickoff_utc"),
            (mapping_provenance,"mapping_provenance"),(reviewed_by,"reviewed_by"),
            (bound_at_utc,"bound_at_utc"))]
        from datetime import datetime
        for name, value in (("kickoff_utc", values[6]), ("bound_at_utc", values[9])):
            try:
                parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            except ValueError as exc:
                raise ValueError(f"{name} must be an ISO-8601 timestamp") from exc
            if parsed.tzinfo is None or parsed.utcoffset() is None:
                raise ValueError(f"{name} must be timezone-aware")
        forecast = self.get_published_forecast_for_account(values[0], values[1], sport_id=sport_id)
        if forecast is None:
            raise ValueError("fixture binding forecast does not belong to this account")
        self._db.execute(
            """INSERT INTO fixture_bindings
               (account_id, forecast_id, canonical_match_id, competition,
                home_team, away_team, kickoff_utc, mapping_provenance,
                reviewed_by, bound_at_utc, sport_id)
               VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            (*values, sport_id),
        )
        self._db.commit()

    def get_published_forecast_for_account(
        self, account_id: str, forecast_id: str, *, sport_id: str | None = None
    ):
        """Return one forecast only within its owning account scope."""
        account_id = self._required(account_id, "account_id")
        forecast_id = self._required(forecast_id, "forecast_id")
        if sport_id is None:
            rows = self._db.execute(
                "SELECT * FROM published_forecasts WHERE account_id=? AND forecast_id=?",
                (account_id, forecast_id),
            ).fetchall()
            if len(rows) > 1:
                raise ValueError("sport_id is required when forecast identity is ambiguous across sports")
            row = rows[0] if rows else None
        else:
            sport_id = self._required_sport_id(sport_id)
            row = self._db.execute(
                "SELECT * FROM published_forecasts WHERE account_id=? AND forecast_id=? AND sport_id=?",
                (account_id, forecast_id, sport_id),
            ).fetchone()
        if row is None:
            return None
        item = dict(row)
        item["payload"] = json.loads(item.pop("payload_json"))
        return item

    def get_fixture_binding_for_account(
        self, account_id: str, forecast_id: str, *, sport_id: str | None = None
    ):
        if sport_id is None:
            rows = self._db.execute(
                "SELECT * FROM fixture_bindings WHERE account_id=? AND forecast_id=?",
                (account_id, forecast_id),
            ).fetchall()
            if len(rows) > 1:
                raise ValueError("sport_id is required when fixture binding identity is ambiguous across sports")
            row = rows[0] if rows else None
        else:
            sport_id = self._required_sport_id(sport_id)
            row = self._db.execute(
                "SELECT * FROM fixture_bindings WHERE account_id=? AND forecast_id=? AND sport_id=?",
                (account_id, forecast_id, sport_id),
            ).fetchone()
        return dict(row) if row else None

    def record_verified_settlement(
        self, *, account_id: str, settlement_id: str, forecast_id: str,
        market_id: str, candidate_id: str, canonical_match_id: str,
        home_goals: int, away_goals: int, outcome: int, settled_at_utc: str,
        source_provenance: dict[str, Any], sport_id: str,
    ) -> None:
        account_id = self._required(account_id, "account_id")
        sport_id = self._required_sport_id(sport_id)
        settlement_id = self._required(settlement_id, "settlement_id")
        forecast_id = self._required(forecast_id, "forecast_id")
        market_id = self._required(market_id, "market_id")
        require_research_eligible_market(sport_id, market_id)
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
        forecast = self.get_published_forecast_for_account(account_id, forecast_id, sport_id=sport_id)
        if forecast is None:
            raise ValueError("forecast does not belong to the requested account")
        if forecast["sport_id"] != sport_id:
            raise ValueError("settlement sport does not match published forecast")
        if (forecast["market_id"], forecast["candidate_id"]) != (market_id, candidate_id):
            raise ValueError("settlement market or candidate does not match published forecast")
        binding = self.get_fixture_binding_for_account(
            account_id, forecast_id, sport_id=sport_id
        )
        if not binding or binding["canonical_match_id"] != canonical_match_id:
            raise ValueError("settlement fixture does not match reviewed account binding")
        if binding["sport_id"] != sport_id:
            raise ValueError("settlement sport does not match reviewed fixture binding")
        from datetime import datetime
        try:
            settled_at = datetime.fromisoformat(settled_at_utc.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("settled_at_utc must be an ISO-8601 timestamp") from exc
        if settled_at.tzinfo is None or settled_at.utcoffset() is None:
            raise ValueError("settled_at_utc must be timezone-aware")
        provenance_json = json.dumps(source_provenance, sort_keys=True, separators=(",", ":"), allow_nan=False)
        values = (
            account_id, settlement_id, forecast_id, market_id, candidate_id,
            canonical_match_id, home_goals, away_goals, expected_outcome, settled_at_utc,
            provenance_json, sport_id,
        )
        existing = self._db.execute(
            "SELECT * FROM verified_settlements WHERE account_id=? AND sport_id=? AND settlement_id=?",
            (account_id, sport_id, settlement_id),
        ).fetchone()
        if existing is not None:
            existing_values = tuple(existing[key] for key in (
                "account_id", "settlement_id", "forecast_id", "market_id", "candidate_id",
                "canonical_match_id", "home_goals", "away_goals", "outcome",
                "settled_at_utc", "source_provenance", "sport_id",
            ))
            if existing_values != values:
                raise ValueError("conflicting reuse of verified settlement identifier")
            return {"status": "existing_settlement_reused", "settlement_id": settlement_id}
        self._db.execute(
            """INSERT INTO verified_settlements
               (account_id, settlement_id, forecast_id, market_id, candidate_id,
                canonical_match_id, home_goals, away_goals, outcome, settled_at_utc,
                source_provenance, sport_id)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            values,
        )
        self._db.commit()
        return {"status": "settlement_recorded", "settlement_id": settlement_id}

    def list_verified_settlements_for_account(
        self, account_id: str, market_id: str, candidate_id: str,
        *, sport_id: str | None = None,
    ):
        """List settlements, optionally restricted to one registered sport."""
        query = (
            "SELECT * FROM verified_settlements "
            "WHERE account_id=? AND market_id=? AND candidate_id=?"
        )
        args: list[Any] = [account_id, market_id, candidate_id]
        if sport_id is not None:
            sport_id = self._required_sport_id(sport_id)
            query += " AND sport_id=?"
            args.append(sport_id)
        query += " ORDER BY settlement_id"
        rows = self._db.execute(query, args).fetchall()
        return [dict(row) for row in rows]

    def close(self) -> None:
        self._db.close()
