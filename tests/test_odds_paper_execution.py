from datetime import datetime, timedelta, timezone
import json
from decimal import Decimal
import sqlite3

import pytest

from omegaplus_engine.odds.ledger import OddsQuoteLedger
from omegaplus_engine.odds.quotes import OddsQuote
from omegaplus_engine.odds.source_reviews import SourceLicenceReview
from omegaplus_engine.odds.paper_execution import PaperExecutionLedger, PaperOrderRequest

UTC = timezone.utc
NOW = datetime(2026, 12, 20, 11, 0, tzinfo=UTC)
KICKOFF = datetime(2026, 12, 20, 14, 0, tzinfo=UTC)
TERMS = "https://feed.example/terms-v1"


def setup_quotes():
    quotes = OddsQuoteLedger()
    quotes.append_source_review(SourceLicenceReview(
        review_id="source-review", source_id="feed-1", decision="approved",
        terms_reference=TERMS, evidence_reference="audit:approved",
        reviewer_id="reviewer", reviewed_at_utc=NOW - timedelta(hours=1),
        effective_from_utc=NOW - timedelta(hours=1),
    ))
    quotes.append(OddsQuote(
        quote_id="q-1", match_id="match-1", source_id="feed-1",
        bookmaker_id="book-1", market_id="over_2_5", selection="over",
        decimal_odds=2.0, quoted_at_utc=NOW - timedelta(seconds=10),
        retrieved_at_utc=NOW, kickoff_utc=KICKOFF, source_record_id="event-1",
        raw_payload_sha256="d" * 64, source_terms_reference=TERMS,
        licence_status="approved",
    ))
    return quotes


def request(key="key-1", *, stake="20", expected_odds="2.0", at=NOW, age=60):
    return PaperOrderRequest(
        idempotency_key=key, portfolio_id="paper-portfolio-1", quote_id="q-1",
        requested_stake=Decimal(stake), expected_decimal_odds=Decimal(expected_odds),
        requested_at_utc=at, max_quote_age=timedelta(seconds=age),
    )


def test_paper_submit_accepts_approved_fresh_quote_without_live_execution():
    quotes = setup_quotes()
    ledger = PaperExecutionLedger()
    result = ledger.submit(quotes, request(), available_balance="100")
    assert result["status"] == "accepted"
    assert result["accepted_decimal_odds"] == "2.0"
    assert result["paper_only"] is True
    assert result["live_execution"] is False
    assert ledger.get_order(result["order_id"])["current_status"] == "accepted"


def test_idempotency_returns_same_result_and_rejects_payload_collision():
    quotes = setup_quotes()
    ledger = PaperExecutionLedger()
    first = ledger.submit(quotes, request(), available_balance="100")
    retry = ledger.submit(quotes, request(), available_balance="1")
    assert retry == first
    with pytest.raises(ValueError, match="idempotency_key reused"):
        ledger.submit(quotes, request(stake="21"), available_balance="100")


def test_open_paper_orders_reserve_portfolio_balance():
    quotes = setup_quotes()
    ledger = PaperExecutionLedger()
    first = ledger.submit(quotes, request(stake="60"), available_balance="100")
    second = ledger.submit(quotes, request("key-2", stake="50"), available_balance="100")
    assert first["status"] == "accepted"
    assert second["status"] == "rejected"
    assert second["reason"] == "insufficient_paper_balance"
    assert second["reserved_balance_before"] == "60"


def test_stale_quote_is_rejected():
    quotes = setup_quotes()
    ledger = PaperExecutionLedger()
    result = ledger.submit(
        quotes, request(at=NOW + timedelta(minutes=2), age=60), available_balance="100"
    )
    assert result["status"] == "rejected"
    assert result["reason"] == "quote_stale"


def test_price_movement_beyond_tolerance_is_rejected():
    quotes = setup_quotes()
    ledger = PaperExecutionLedger()
    result = ledger.submit(
        quotes, request(expected_odds="2.2"), available_balance="100"
    )
    assert result["status"] == "rejected"
    assert result["reason"] == "price_moved_beyond_tolerance"


def test_unapproved_quote_is_rejected():
    quotes = OddsQuoteLedger()
    quotes.append(OddsQuote(
        quote_id="q-1", match_id="match-1", source_id="feed-1",
        bookmaker_id="book-1", market_id="over_2_5", selection="over",
        decimal_odds=2.0, quoted_at_utc=NOW - timedelta(seconds=10),
        retrieved_at_utc=NOW, kickoff_utc=KICKOFF, source_record_id="event-1",
        raw_payload_sha256="d" * 64, source_terms_reference=TERMS,
        licence_status="approved",
    ))
    ledger = PaperExecutionLedger()
    result = ledger.submit(quotes, request(), available_balance="100")
    assert result["status"] == "rejected"
    assert result["reason"] == "quote_not_authoritatively_approved"


def test_partial_acceptance_reduces_reserved_balance():
    quotes = setup_quotes()
    ledger = PaperExecutionLedger()
    first = ledger.submit(quotes, request(stake="60"), available_balance="100")
    ledger.record_event(
        first["order_id"], "partial-1", "partially_accepted",
        NOW + timedelta(seconds=1), accepted_stake="30",
    )
    second = ledger.submit(quotes, request("key-2", stake="70", at=NOW + timedelta(seconds=2)),
                           available_balance="100")
    assert second["status"] == "accepted"
    assert second["reserved_balance_before"] == "30"


def test_partial_acceptance_requires_a_valid_partial_amount():
    quotes = setup_quotes()
    ledger = PaperExecutionLedger()
    order = ledger.submit(quotes, request(stake="60"), available_balance="100")
    with pytest.raises(ValueError, match="require accepted_stake"):
        ledger.record_event(order["order_id"], "partial-1", "partially_accepted", NOW + timedelta(seconds=1))
    with pytest.raises(ValueError, match="less than requested"):
        ledger.record_event(order["order_id"], "partial-2", "partially_accepted",
                            NOW + timedelta(seconds=1), accepted_stake="60")


def test_terminal_event_releases_reservation_and_prevents_more_transitions():
    quotes = setup_quotes()
    ledger = PaperExecutionLedger()
    first = ledger.submit(quotes, request(stake="60"), available_balance="100")
    ledger.record_event(first["order_id"], "cancel-1", "cancelled", NOW + timedelta(seconds=1))
    second = ledger.submit(quotes, request("key-2", stake="100", at=NOW + timedelta(seconds=2)),
                           available_balance="100")
    assert second["status"] == "accepted"
    with pytest.raises(ValueError, match="unsupported paper order lifecycle status"):
        ledger.record_event(first["order_id"], "settle-1", "settled", NOW + timedelta(seconds=3))


def test_lifecycle_events_are_idempotent_and_append_only():
    quotes = setup_quotes()
    ledger = PaperExecutionLedger()
    first = ledger.submit(quotes, request(), available_balance="100")
    event = ledger.record_event(first["order_id"], "cancel-1", "cancelled", NOW + timedelta(seconds=1))
    assert ledger.record_event(first["order_id"], "cancel-1", "cancelled", NOW + timedelta(seconds=1)) == event
    with pytest.raises(ValueError, match="collision"):
        ledger.record_event(
            first["order_id"], "cancel-1", "partially_accepted",
            NOW + timedelta(seconds=1), accepted_stake="5",
        )


def test_zero_available_balance_is_a_clean_rejection():
    quotes = setup_quotes()
    ledger = PaperExecutionLedger()
    result = ledger.submit(quotes, request(), available_balance="0")
    assert result["status"] == "rejected"
    assert result["reason"] == "insufficient_paper_balance"


def test_zero_price_drift_tolerance_is_valid():
    quotes = setup_quotes()
    ledger = PaperExecutionLedger()
    exact = PaperOrderRequest(
        idempotency_key="exact", portfolio_id="paper-portfolio-1", quote_id="q-1",
        requested_stake=Decimal("10"), expected_decimal_odds=Decimal("2.0"),
        requested_at_utc=NOW, max_price_drift_fraction=Decimal("0"),
    )
    assert ledger.submit(quotes, exact, available_balance="100")["status"] == "accepted"



def test_paper_orders_and_events_persist_and_are_append_only(tmp_path):
    quotes = setup_quotes()
    database = tmp_path / "paper-orders.sqlite"
    ledger = PaperExecutionLedger(database)
    result = ledger.submit(quotes, request(), available_balance="100")
    ledger.record_event(result["order_id"], "cancel-1", "cancelled", NOW + timedelta(seconds=1))
    ledger.close()
    reopened = PaperExecutionLedger(database)
    assert reopened.get_order(result["order_id"])["current_status"] == "cancelled"
    assert [event["status"] for event in reopened.events(result["order_id"])] == ["accepted", "cancelled"]
    with sqlite3.connect(database) as connection:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute("DELETE FROM paper_orders")
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute("UPDATE paper_order_events SET status='void'")


def test_get_order_reports_partially_accepted_amount():
    quotes = setup_quotes()
    ledger = PaperExecutionLedger()
    result = ledger.submit(quotes, request(stake="60"), available_balance="100")
    ledger.record_event(
        result["order_id"], "partial-1", "partially_accepted",
        NOW + timedelta(seconds=1), accepted_stake="25",
    )
    current = ledger.get_order(result["order_id"])
    assert current["current_status"] == "partially_accepted"
    assert current["accepted_stake"] == "25"



def test_settlement_requires_post_kickoff_and_provenance_reference():
    quotes = setup_quotes()
    ledger = PaperExecutionLedger()
    order = ledger.submit(quotes, request(), available_balance="100")
    with pytest.raises(ValueError, match="cannot precede fixture kickoff"):
        ledger.record_settlement(
            order["order_id"], "settle-1", "won", "over", "results:match-1",
            KICKOFF - timedelta(seconds=1),
        )
    with pytest.raises(ValueError, match="source_reference"):
        ledger.record_settlement(
            order["order_id"], "settle-2", "won", "over", " ",
            KICKOFF + timedelta(hours=1),
        )


def test_settlement_is_append_only_idempotent_and_correctable():
    quotes = setup_quotes()
    ledger = PaperExecutionLedger()
    order = ledger.submit(quotes, request(), available_balance="100")
    first = ledger.record_settlement(
        order["order_id"], "settle-1", "won", "over", "results:official-1",
        KICKOFF + timedelta(hours=2), scoreline="3-1",
    )
    assert ledger.record_settlement(
        order["order_id"], "settle-1", "won", "over", "results:official-1",
        KICKOFF + timedelta(hours=2), scoreline="3-1",
    ) == first
    corrected = ledger.record_settlement(
        order["order_id"], "settle-2", "lost", "under", "results:correction-2",
        KICKOFF + timedelta(days=1), correction_of="settle-1",
        reason="official score correction",
    )
    assert corrected["correction_of"] == "settle-1"
    assert [item["settlement_id"] for item in ledger.settlements(order["order_id"])] == [
        "settle-1", "settle-2"
    ]
    settled_order = ledger.get_order(order["order_id"])
    assert settled_order["current_status"] == "settled"
    assert settled_order["accepted_stake"] == "20"


def test_settlement_correction_must_reference_latest_record():
    quotes = setup_quotes()
    ledger = PaperExecutionLedger()
    order = ledger.submit(quotes, request(), available_balance="100")
    ledger.record_settlement(
        order["order_id"], "settle-1", "won", "over", "results:official",
        KICKOFF + timedelta(hours=1),
    )
    ledger.record_settlement(
        order["order_id"], "settle-2", "lost", "under", "results:correction",
        KICKOFF + timedelta(days=1), correction_of="settle-1",
    )
    with pytest.raises(ValueError, match="latest settlement ID"):
        ledger.record_settlement(
            order["order_id"], "settle-3", "won", "over", "results:old-correction",
            KICKOFF + timedelta(days=2), correction_of="settle-1",
        )


def test_void_settlement_releases_open_paper_exposure():
    quotes = setup_quotes()
    ledger = PaperExecutionLedger()
    first = ledger.submit(quotes, request(stake="60"), available_balance="100")
    ledger.record_settlement(
        first["order_id"], "void-1", "void", None, "results:abandoned",
        KICKOFF + timedelta(hours=1), reason="fixture voided",
    )
    second = ledger.submit(
        quotes, request("key-2", stake="100", at=KICKOFF + timedelta(hours=2), age=86400),
        available_balance="100",
    )
    assert second["status"] == "rejected"
    assert second["reason"] == "fixture_already_started"


def test_settlement_outcome_must_agree_with_won_or_lost_status():
    quotes = setup_quotes()
    ledger = PaperExecutionLedger()
    order = ledger.submit(quotes, request(), available_balance="100")
    with pytest.raises(ValueError, match="does not match selected"):
        ledger.record_settlement(
            order["order_id"], "settle-1", "won", "under", "results:source",
            KICKOFF + timedelta(hours=1),
        )


def test_settlement_rows_are_append_only(tmp_path):
    quotes = setup_quotes()
    database = tmp_path / "paper-settlements.sqlite"
    ledger = PaperExecutionLedger(database)
    order = ledger.submit(quotes, request(), available_balance="100")
    ledger.record_settlement(
        order["order_id"], "settle-1", "won", "over", "results:source",
        KICKOFF + timedelta(hours=1),
    )
    with sqlite3.connect(database) as connection:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute("DELETE FROM paper_order_settlements")


def test_settlement_rejects_outcomes_outside_registered_market():
    quotes = setup_quotes()
    ledger = PaperExecutionLedger()
    order = ledger.submit(quotes, request(), available_balance="100")
    with pytest.raises(ValueError, match="registered market outcome contract"):
        ledger.record_settlement(
            order["order_id"], "settle-invalid", "lost", "draw", "results:source",
            KICKOFF + timedelta(hours=1),
        )


def test_market_without_push_outcome_cannot_be_settled_as_push():
    quotes = setup_quotes()
    ledger = PaperExecutionLedger()
    order = ledger.submit(quotes, request(), available_balance="100")
    with pytest.raises(ValueError, match="won, lost or void"):
        ledger.record_settlement(
            order["order_id"], "settle-push", "push", "push", "results:source",
            KICKOFF + timedelta(hours=1),
        )


def test_database_constraint_rejects_unsupported_push_settlement(tmp_path):
    database = tmp_path / "paper-no-push.sqlite"
    ledger = PaperExecutionLedger(database)
    with sqlite3.connect(database) as connection:
        with pytest.raises(sqlite3.IntegrityError, match="CHECK constraint failed"):
            connection.execute(
                """INSERT INTO paper_order_settlements
                (settlement_id, order_id, settlement_status, observed_outcome,
                 source_reference, scoreline, settled_at_utc, correction_of, reason, record_json)
                VALUES ('s1', 'missing-order', 'push', 'push', 'source', NULL,
                        '2026-12-21T00:00:00Z', NULL, NULL, '{}')"""
            )
    ledger.close()


def test_partial_acceptance_settles_only_the_accepted_stake_and_corrections_preserve_it():
    quotes = setup_quotes()
    ledger = PaperExecutionLedger()
    order = ledger.submit(quotes, request(stake="60"), available_balance="100")
    ledger.record_event(
        order["order_id"], "partial-settle-1", "partially_accepted",
        NOW + timedelta(seconds=1), accepted_stake="25",
    )
    first = ledger.record_settlement(
        order["order_id"], "partial-settlement-1", "won", "over",
        "results:official-partial", KICKOFF + timedelta(hours=1), scoreline="3-1",
    )
    assert first["accepted_stake"] == "25"
    corrected = ledger.record_settlement(
        order["order_id"], "partial-settlement-2", "lost", "under",
        "results:official-correction", KICKOFF + timedelta(days=1),
        correction_of="partial-settlement-1",
    )
    assert corrected["accepted_stake"] == "25"
    assert [item["accepted_stake"] for item in ledger.settlements(order["order_id"])] == ["25", "25"]


def test_cancelled_order_cannot_receive_initial_settlement():
    quotes = setup_quotes()
    ledger = PaperExecutionLedger()
    order = ledger.submit(quotes, request(), available_balance="100")
    ledger.record_event(
        order["order_id"], "cancel-before-settle", "cancelled",
        NOW + timedelta(seconds=1),
    )
    with pytest.raises(ValueError, match="only open accepted paper orders"):
        ledger.record_settlement(
            order["order_id"], "cancelled-settlement", "won", "over",
            "results:official", KICKOFF + timedelta(hours=1),
        )
    assert ledger.settlements(order["order_id"]) == []


def test_rejected_order_cannot_receive_initial_settlement():
    quotes = OddsQuoteLedger()
    ledger = PaperExecutionLedger()
    order = ledger.submit(quotes, request(), available_balance="100")
    assert order["status"] == "rejected"
    with pytest.raises(ValueError, match="only open accepted paper orders"):
        ledger.record_settlement(
            order["order_id"], "rejected-settlement", "won", "over",
            "results:official", KICKOFF + timedelta(hours=1),
        )
    assert ledger.settlements(order["order_id"]) == []


def test_settlement_id_collision_rejects_changed_evidence():
    quotes = setup_quotes()
    ledger = PaperExecutionLedger()
    order = ledger.submit(quotes, request(), available_balance="100")
    ledger.record_settlement(
        order["order_id"], "settlement-collision", "won", "over",
        "results:official", KICKOFF + timedelta(hours=1),
    )
    with pytest.raises(ValueError, match="collision"):
        ledger.record_settlement(
            order["order_id"], "settlement-collision", "lost", "under",
            "results:changed", KICKOFF + timedelta(hours=1),
        )


def test_original_settlement_retry_remains_idempotent_after_correction():
    quotes = setup_quotes()
    ledger = PaperExecutionLedger()
    order = ledger.submit(quotes, request(), available_balance="100")
    first = ledger.record_settlement(
        order["order_id"], "settle-original", "won", "over",
        "results:original", KICKOFF + timedelta(hours=1),
    )
    ledger.record_settlement(
        order["order_id"], "settle-correction", "lost", "under",
        "results:corrected", KICKOFF + timedelta(days=1),
        correction_of="settle-original",
    )
    assert ledger.record_settlement(
        order["order_id"], "settle-original", "won", "over",
        "results:original", KICKOFF + timedelta(hours=1),
    ) == first


def test_legacy_settlement_without_accepted_stake_remains_retryable_and_correctable():
    quotes = setup_quotes()
    ledger = PaperExecutionLedger()
    order = ledger.submit(quotes, request(), available_balance="100")
    original = ledger.record_settlement(
        order["order_id"], "legacy-settle-1", "won", "over", "results:legacy",
        KICKOFF + timedelta(hours=1),
    )

    # Simulate a row written by the pre-Work-Plan-35 schema/serializer.
    ledger._connection.execute("DROP TRIGGER paper_settlements_no_update")
    legacy_record = dict(original)
    legacy_record.pop("accepted_stake")
    ledger._connection.execute(
        "UPDATE paper_order_settlements SET record_json = ? WHERE settlement_id = ?",
        (json.dumps(legacy_record, sort_keys=True, separators=(",", ":")), "legacy-settle-1"),
    )
    ledger._connection.execute(
        """CREATE TRIGGER paper_settlements_no_update BEFORE UPDATE ON paper_order_settlements
        BEGIN SELECT RAISE(ABORT, 'paper settlements are append-only'); END"""
    )

    retry = ledger.record_settlement(
        order["order_id"], "legacy-settle-1", "won", "over", "results:legacy",
        KICKOFF + timedelta(hours=1),
    )
    assert retry["accepted_stake"] == "20"

    corrected = ledger.record_settlement(
        order["order_id"], "legacy-settle-2", "lost", "under", "results:legacy-correction",
        KICKOFF + timedelta(days=1), correction_of="legacy-settle-1",
    )
    assert corrected["accepted_stake"] == "20"
