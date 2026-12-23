import hashlib
import json
import sqlite3

import pytest

from omegaplus_engine.strategy.account_forecast_ledger import AccountScopedForecastLedger


def test_forecast_pages_are_isolated_by_account_and_stably_paginated():
    ledger = AccountScopedForecastLedger()
    for account, prefix in (("acct-a", "a"), ("acct-b", "b")):
        for index in range(3):
            ledger.record_published_forecast(
                account, "over_2_5", "champion", f"{prefix}-{index}",
                f"2026-12-17T10:0{index}:00Z",
                {"match_id": f"{prefix}-match-{index}", "market": "over_2_5"},
                sport_id="football",
            )

    first = ledger.list_forecasts_page_for_account(
        "acct-a", "over_2_5", "champion", limit=2
    )
    assert [item["forecast_id"] for item in first["items"]] == ["a-0", "a-1"]
    assert first["has_more"] is True
    second = ledger.list_forecasts_page_for_account(
        "acct-a", "over_2_5", "champion", limit=2, cursor=first["next_cursor"]
    )
    assert [item["forecast_id"] for item in second["items"]] == ["a-2"]
    assert second["has_more"] is False

    other = ledger.list_forecasts_page_for_account(
        "acct-b", "over_2_5", "champion", limit=10
    )
    assert [item["forecast_id"] for item in other["items"]] == ["b-0", "b-1", "b-2"]
    with pytest.raises(ValueError, match="does not belong"):
        ledger.list_forecasts_page_for_account(
            "acct-b", "over_2_5", "champion", limit=2, cursor=first["next_cursor"]
        )


def test_account_scope_is_applied_even_when_forecast_ids_overlap():
    ledger = AccountScopedForecastLedger()
    for account, team in (("acct-a", "Alpha"), ("acct-b", "Beta")):
        ledger.record_published_forecast(
            account, "over_2_5", "champion", "same-id",
            "2026-12-17T10:00:00Z", {"home_team": team}, sport_id="football",
        )
    a = ledger.list_forecasts_page_for_account("acct-a", "over_2_5", "champion")
    b = ledger.list_forecasts_page_for_account("acct-b", "over_2_5", "champion")
    assert a["items"][0]["home_team"] == "Alpha"
    assert b["items"][0]["home_team"] == "Beta"


def test_publication_is_idempotent_but_conflicting_reuse_is_rejected():
    ledger = AccountScopedForecastLedger()
    args = ("acct-a", "over_2_5", "champion", "f-1", "2026-12-17T10:00:00Z")
    payload = {"match_id": "match-1"}
    assert ledger.record_published_forecast(*args, payload, sport_id="football")["status"] == "forecast_recorded"
    assert ledger.record_published_forecast(*args, payload, sport_id="football")["status"] == "existing_forecast_reused"
    with pytest.raises(ValueError, match="conflicting"):
        ledger.record_published_forecast(*args, {"match_id": "tampered"}, sport_id="football")


def test_published_forecasts_cannot_be_updated_or_deleted():
    ledger = AccountScopedForecastLedger()
    ledger.record_published_forecast(
        "acct-a", "over_2_5", "champion", "f-1",
        "2026-12-17T10:00:00Z", {"match_id": "match-1"}, sport_id="football",
    )
    with pytest.raises(sqlite3.IntegrityError, match="immutable"):
        ledger._db.execute(
            "UPDATE published_forecasts SET payload_json = '{}' WHERE forecast_id = 'f-1'"
        )
    with pytest.raises(sqlite3.IntegrityError, match="immutable"):
        ledger._db.execute("DELETE FROM published_forecasts WHERE forecast_id = 'f-1'")


@pytest.mark.parametrize("limit", [0, -1, 101, True, 1.5, "10"])
def test_page_limit_validation(limit):
    ledger = AccountScopedForecastLedger()
    with pytest.raises(ValueError, match="limit"):
        ledger.list_forecasts_page_for_account(
            "acct-a", "over_2_5", "champion", limit=limit
        )


def test_malformed_cursor_is_rejected():
    ledger = AccountScopedForecastLedger()
    with pytest.raises(ValueError, match="cursor"):
        ledger.list_forecasts_page_for_account(
            "acct-a", "over_2_5", "champion", cursor="not-a-valid-cursor"
        )


def test_ledger_adds_nullable_sport_scope_columns_and_reports_unresolved_rows(tmp_path):
    database = tmp_path / "legacy-ledger.sqlite"
    connection = sqlite3.connect(database)
    connection.execute(
        """CREATE TABLE published_forecasts (
            account_id TEXT NOT NULL,
            market_id TEXT NOT NULL,
            candidate_id TEXT NOT NULL,
            forecast_id TEXT NOT NULL,
            published_at_utc TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            payload_sha256 TEXT NOT NULL,
            PRIMARY KEY (account_id, forecast_id)
        )"""
    )
    connection.execute(
        "INSERT INTO published_forecasts VALUES (?,?,?,?,?,?,?)",
        ("acct-a", "over_2_5", "champion", "legacy-1",
         "2026-12-17T08:00:00Z", '{"match_id":"legacy-match"}', "legacy-digest"),
    )
    connection.commit()
    connection.close()

    ledger = AccountScopedForecastLedger(str(database))
    try:
        columns = {
            table: {
                row["name"] for row in ledger._db.execute(
                    f"PRAGMA table_info({table})"
                ).fetchall()
            }
            for table in (
                "published_forecasts", "fixture_bindings", "verified_settlements"
            )
        }
        assert all("sport_id" in names for names in columns.values())
        legacy = ledger.get_published_forecast_for_account("acct-a", "legacy-1")
        assert legacy["payload"] == {"match_id": "legacy-match"}
        assert legacy["sport_id"] is None

        audit = ledger.sport_scope_audit()
        assert audit["tables"]["published_forecasts"]["unresolved_rows"] == 1
        assert audit["tables"]["fixture_bindings"]["unresolved_rows"] == 0
        assert audit["tables"]["verified_settlements"]["unresolved_rows"] == 0
        assert audit["release_ready"] is False
    finally:
        ledger.close()


def test_new_ledger_schema_includes_sport_scope_indexes():
    ledger = AccountScopedForecastLedger()
    try:
        indexes = {
            row["name"] for row in ledger._db.execute(
                "SELECT name FROM sqlite_master WHERE type='index'"
            ).fetchall()
        }
        assert "idx_published_forecasts_account_sport_forecast" in indexes
        assert "idx_fixture_bindings_account_sport_forecast" in indexes
        assert "idx_verified_settlements_account_sport_forecast" in indexes
        audit = ledger.sport_scope_audit()
        assert audit["release_ready"] is True
    finally:
        ledger.close()


def test_ledger_scope_audit_detects_cross_sport_fixture_binding():
    ledger = AccountScopedForecastLedger()
    try:
        ledger._db.execute(
            """INSERT INTO published_forecasts
               (account_id, market_id, candidate_id, forecast_id,
                published_at_utc, payload_json, payload_sha256, sport_id)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            ("acct-a", "over_2_5", "champion", "scoped-1",
             "2026-12-17T08:00:00Z", "{}", "digest", "football"),
        )
        ledger._db.execute("DROP TRIGGER fixture_bindings_sport_matches_forecast")
        ledger._db.commit()
        ledger._db.execute("PRAGMA foreign_keys = OFF")
        ledger._db.execute(
            """INSERT INTO fixture_bindings
               (account_id, forecast_id, canonical_match_id, competition,
                home_team, away_team, kickoff_utc, mapping_provenance,
                reviewed_by, bound_at_utc, sport_id)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            ("acct-a", "scoped-1", "match-1", "League One", "Alpha", "Beta",
             "2026-12-17T10:00:00Z", "reviewed", "reviewer",
             "2026-12-17T08:01:00Z", "basketball"),
        )
        ledger._db.commit()

        audit = ledger.sport_scope_audit()
        assert audit["cross_table_scope_mismatches"][
            "fixture_binding_vs_forecast"
        ] == 1
        assert audit["release_ready"] is False
    finally:
        ledger.close()


def test_new_forecast_writes_require_registered_sport_identity():
    ledger = AccountScopedForecastLedger()
    args = ("acct-a", "over_2_5", "champion", "f-sport", "2026-12-17T10:00:00Z", {})
    with pytest.raises(TypeError):
        ledger.record_published_forecast(*args)
    with pytest.raises(ValueError, match="unknown sport_id"):
        ledger.record_published_forecast(*args, sport_id="rugby")
    assert ledger.get_published_forecast_for_account("acct-a", "f-sport") is None


def test_fixture_binding_database_trigger_rejects_missing_or_mismatched_scope():
    ledger = AccountScopedForecastLedger()
    ledger.record_published_forecast(
        "acct-a", "over_2_5", "champion", "f-sport",
        "2026-12-17T10:00:00Z", {}, sport_id="football",
    )
    with pytest.raises(sqlite3.IntegrityError, match="sport_id must match"):
        ledger._db.execute(
            """INSERT INTO fixture_bindings
               (account_id, forecast_id, canonical_match_id, competition,
                home_team, away_team, kickoff_utc, mapping_provenance,
                reviewed_by, bound_at_utc, sport_id)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            ("acct-a", "f-sport", "m1", "League", "A", "B",
             "2026-12-17T10:00:00Z", "reviewed", "reviewer",
             "2026-12-17T08:00:00Z", "basketball"),
        )
    ledger.close()


def test_settlement_database_trigger_rejects_sport_mismatch():
    ledger = AccountScopedForecastLedger()
    ledger.record_published_forecast(
        "acct-a", "over_2_5", "champion", "f-settle",
        "2026-12-17T08:00:00Z", {}, sport_id="football",
    )
    ledger.record_fixture_binding(
        "acct-a", "f-settle", canonical_match_id="match-1",
        competition="League One", home_team="Alpha", away_team="Beta",
        kickoff_utc="2026-12-17T10:00:00Z", mapping_provenance="reviewed",
        reviewed_by="reviewer", bound_at_utc="2026-12-17T08:01:00Z",
        sport_id="football",
    )
    with pytest.raises(sqlite3.IntegrityError, match="sport_id must match"):
        ledger._db.execute(
            """INSERT INTO verified_settlements
               (account_id, settlement_id, forecast_id, market_id, candidate_id,
                canonical_match_id, home_goals, away_goals, outcome, settled_at_utc,
                source_provenance, sport_id)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            ("acct-a", "s-1", "f-settle", "over_2_5", "champion", "match-1",
             2, 1, 1, "2026-12-17T12:00:00Z", '{"source":"test"}', "basketball"),
        )
    ledger.close()


def test_database_rejects_unregistered_sport_on_direct_forecast_insert():
    ledger = AccountScopedForecastLedger()
    with pytest.raises(sqlite3.IntegrityError, match="sport_id must be registered"):
        ledger._db.execute(
            """INSERT INTO published_forecasts
               (account_id, sport_id, market_id, candidate_id, forecast_id,
                published_at_utc, payload_json, payload_sha256)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            ("acct-a", "rugby", "market", "candidate", "f-unknown",
             "2026-12-17T10:00:00Z", "{}", "digest"),
        )
    ledger.close()


def test_composite_sport_identity_allows_same_account_forecast_id_in_two_sports():
    ledger = AccountScopedForecastLedger()
    try:
        # Seed both sport scopes directly: this test exercises composite database
        # identity, not the production publication gate (basketball is planned).
        for sport, team in (("football", "Alpha FC"), ("basketball", "Alpha BC")):
            payload = json.dumps({"home_team": team}, sort_keys=True, separators=(",", ":"))
            digest = hashlib.sha256(payload.encode()).hexdigest()
            ledger._db.execute(
                """INSERT INTO published_forecasts
                   (account_id, sport_id, market_id, candidate_id, forecast_id,
                    published_at_utc, payload_json, payload_sha256)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                ("acct-a", sport, "over_2_5", "candidate", "shared-id",
                 "2026-12-17T08:00:00Z", payload, digest),
            )
            ledger._db.execute(
                """INSERT INTO fixture_bindings
                   (account_id, sport_id, forecast_id, canonical_match_id, competition,
                    home_team, away_team, kickoff_utc, mapping_provenance, reviewed_by,
                    bound_at_utc)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                ("acct-a", sport, "shared-id", f"{sport}-match", f"{sport} league",
                 team, "Opponent", "2026-12-17T10:00:00Z", "reviewed", "reviewer",
                 "2026-12-17T08:01:00Z"),
            )
        ledger._db.commit()

        football = ledger.get_published_forecast_for_account(
            "acct-a", "shared-id", sport_id="football"
        )
        basketball = ledger.get_published_forecast_for_account(
            "acct-a", "shared-id", sport_id="basketball"
        )
        assert football["payload"]["home_team"] == "Alpha FC"
        assert basketball["payload"]["home_team"] == "Alpha BC"
        assert ledger.get_fixture_binding_for_account(
            "acct-a", "shared-id", sport_id="football"
        )["canonical_match_id"] == "football-match"
        assert ledger.get_fixture_binding_for_account(
            "acct-a", "shared-id", sport_id="basketball"
        )["canonical_match_id"] == "basketball-match"

        primary_key = [
            row["name"] for row in sorted(
                (row for row in ledger._db.execute(
                    "PRAGMA table_info(published_forecasts)"
                ).fetchall() if row["pk"]),
                key=lambda row: row["pk"],
            )
        ]
        assert primary_key == ["account_id", "sport_id", "forecast_id"]
        assert ledger.sport_scope_audit()["release_ready"] is True
        assert ledger._db.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        ledger.close()


def test_legacy_unscoped_forecast_identity_remains_unique_after_key_migration(tmp_path):
    database = tmp_path / "legacy-identity.sqlite"
    connection = sqlite3.connect(database)
    connection.execute(
        """CREATE TABLE published_forecasts (
            account_id TEXT NOT NULL, market_id TEXT NOT NULL,
            candidate_id TEXT NOT NULL, forecast_id TEXT NOT NULL,
            published_at_utc TEXT NOT NULL, payload_json TEXT NOT NULL,
            payload_sha256 TEXT NOT NULL, PRIMARY KEY(account_id, forecast_id)
        )"""
    )
    connection.execute(
        "INSERT INTO published_forecasts VALUES (?,?,?,?,?,?,?)",
        ("acct-a", "over_2_5", "candidate", "legacy-id",
         "2026-12-17T08:00:00Z", "{}", "digest"),
    )
    connection.commit()
    connection.close()

    ledger = AccountScopedForecastLedger(str(database))
    try:
        with pytest.raises(sqlite3.IntegrityError):
            ledger._db.execute(
                """INSERT INTO published_forecasts
                   (account_id, sport_id, market_id, candidate_id, forecast_id,
                    published_at_utc, payload_json, payload_sha256)
                   VALUES (?, NULL, ?, ?, ?, ?, ?, ?)""",
                ("acct-a", "over_2_5", "candidate", "legacy-id",
                 "2026-12-17T08:01:00Z", "{}", "different"),
            )
    finally:
        ledger.close()


def test_cross_sport_forecast_pagination_uses_composite_cursor():
    ledger = AccountScopedForecastLedger()
    try:
        # Seed all three scopes directly to test composite cursor ordering.
        # Basketball and tennis are planned and cannot use this production write path.
        for sport in ("football", "basketball", "tennis"):
            for index in range(2):
                payload = json.dumps(
                    {"sport": sport, "index": index}, sort_keys=True, separators=(",", ":")
                )
                digest = hashlib.sha256(payload.encode()).hexdigest()
                ledger._db.execute(
                    """INSERT INTO published_forecasts
                       (account_id, sport_id, market_id, candidate_id, forecast_id,
                        published_at_utc, payload_json, payload_sha256)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    ("acct-a", sport, "over_2_5", "candidate", f"same-{index}",
                     f"2026-12-17T08:0{index}:00Z", payload, digest),
                )
        ledger._db.commit()
        first = ledger.list_forecasts_page_for_account(
            "acct-a", "over_2_5", "candidate", limit=2
        )
        assert [(x["sport_id"], x["forecast_id"]) for x in first["items"]] == [
            ("basketball", "same-0"), ("basketball", "same-1")
        ]
        second = ledger.list_forecasts_page_for_account(
            "acct-a", "over_2_5", "candidate", limit=2, cursor=first["next_cursor"]
        )
        assert [(x["sport_id"], x["forecast_id"]) for x in second["items"]] == [
            ("football", "same-0"), ("football", "same-1")
        ]
        filtered = ledger.list_forecasts_page_for_account(
            "acct-a", "over_2_5", "candidate", limit=1, sport_id="tennis"
        )
        assert [x["forecast_id"] for x in filtered["items"]] == ["same-0"]
        with pytest.raises(ValueError, match="sport filter"):
            ledger.list_forecasts_page_for_account(
                "acct-a", "over_2_5", "candidate", limit=1,
                cursor=filtered["next_cursor"], sport_id="football",
            )
    finally:
        ledger.close()



def test_publication_rejects_incompatible_and_planned_sport_market_pairs():
    ledger = AccountScopedForecastLedger()
    with pytest.raises(ValueError, match="not supported by sport"):
        ledger.record_published_forecast(
            "acct-a", "over_2_5", "candidate", "basketball-over",
            "2026-12-17T08:00:00Z", {}, sport_id="basketball",
        )
    with pytest.raises(ValueError, match="not research-eligible"):
        ledger.record_published_forecast(
            "acct-a", "over_1_5", "candidate", "planned-market",
            "2026-12-17T08:00:00Z", {}, sport_id="football",
        )
    assert ledger.list_forecasts_page_for_account(
        "acct-a", "over_2_5", "candidate"
    )["items"] == []
    ledger.close()


def test_settlement_rejects_planned_or_incompatible_sport_market_pair():
    ledger = AccountScopedForecastLedger()
    # Seed a planned-sport record at the storage layer to isolate the settlement
    # boundary from the publication boundary.
    payload = json.dumps({}, sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256(payload.encode()).hexdigest()
    ledger._db.execute(
        """INSERT INTO published_forecasts
           (account_id, sport_id, market_id, candidate_id, forecast_id,
            published_at_utc, payload_json, payload_sha256)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        ("acct-a", "basketball", "over_2_5", "candidate", "planned-f",
         "2026-12-17T08:00:00Z", payload, digest),
    )
    ledger._db.commit()
    with pytest.raises(ValueError, match="not supported by sport"):
        ledger.record_verified_settlement(
            account_id="acct-a", settlement_id="settle-1", forecast_id="planned-f",
            market_id="over_2_5", candidate_id="candidate",
            canonical_match_id="basketball-match", home_goals=2, away_goals=1,
            outcome=1, settled_at_utc="2026-12-17T12:00:00Z",
            source_provenance={"source": "test"}, sport_id="basketball",
        )
    ledger.close()
