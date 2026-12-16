import sqlite3
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.odds import OddsQuote
from omegaplus_engine.odds.ledger import OddsQuoteLedger
from omegaplus_engine.odds.source_reviews import SourceLicenceReview

UTC = timezone.utc
KICKOFF = datetime(2026, 12, 20, 18, 0, tzinfo=UTC)


def make_quote(**overrides):
    values = {
        "quote_id": "q-001",
        "match_id": "match-001",
        "source_id": "feed-a",
        "bookmaker_id": "book-a",
        "market_id": "over_2_5",
        "selection": "over",
        "decimal_odds": 1.91,
        "quoted_at_utc": KICKOFF - timedelta(hours=2, minutes=1),
        "retrieved_at_utc": KICKOFF - timedelta(hours=2),
        "kickoff_utc": KICKOFF,
        "source_record_id": "event-001",
        "raw_payload_sha256": "a" * 64,
        "source_terms_reference": "https://provider.example/terms",
        "licence_status": "pending",
        "line": 2.5,
    }
    values.update(overrides)
    return OddsQuote(**values)


def test_append_and_read_persisted_quote(tmp_path):
    path = tmp_path / "odds.sqlite"
    ledger = OddsQuoteLedger(path)
    assert ledger.append(make_quote()) == "q-001"
    ledger.close()

    reopened = OddsQuoteLedger(path)
    assert reopened.get("q-001")["decimal_odds"] == 1.91
    assert reopened.count() == 1


def test_identical_retry_is_idempotent():
    ledger = OddsQuoteLedger()
    quote = make_quote()
    assert ledger.append(quote) == ledger.append(quote)
    assert ledger.count() == 1


def test_conflicting_quote_id_reuse_is_rejected():
    ledger = OddsQuoteLedger()
    ledger.append(make_quote())
    with pytest.raises(ValueError, match="collision"):
        ledger.append(make_quote(decimal_odds=2.05))
    assert ledger.count() == 1


def test_ledger_rejects_update_and_delete(tmp_path):
    path = tmp_path / "odds.sqlite"
    ledger = OddsQuoteLedger(path)
    ledger.append(make_quote())
    with sqlite3.connect(path) as connection:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute("UPDATE odds_quotes SET decimal_odds=2.0")
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute("DELETE FROM odds_quotes")



def approve(ledger, source_id='feed-a', terms='https://provider.example/terms', effective=None, expires=None, review_id='review-1'):
    when = effective or KICKOFF - timedelta(hours=5)
    ledger.append_source_review(SourceLicenceReview(review_id=review_id, source_id=source_id, decision='approved', terms_reference=terms, evidence_reference='audit:licence-check-001', reviewer_id='compliance-reviewer-1', reviewed_at_utc=when, effective_from_utc=when, expires_at_utc=expires))

def test_filters_and_licence_gate():
    ledger = OddsQuoteLedger()
    ledger.append(make_quote(quote_id="pending"))
    ledger.append(make_quote(
        quote_id="approved", source_id="feed-b", licence_status="approved",
        quoted_at_utc=KICKOFF - timedelta(hours=1, minutes=1),
        retrieved_at_utc=KICKOFF - timedelta(hours=1),
    ))
    approve(ledger, source_id="feed-b", review_id="review-feed-b")
    assert ledger.count(eligible_only=True) == 1
    assert [q["quote_id"] for q in ledger.list_quotes(eligible_only=True)] == ["approved"]
    assert len(ledger.list_quotes(match_id="match-001", market_id="over_2_5")) == 2


def test_as_of_filter_excludes_later_retrievals():
    ledger = OddsQuoteLedger()
    ledger.append(make_quote(
        quote_id="early",
        quoted_at_utc=KICKOFF - timedelta(hours=3, minutes=1),
        retrieved_at_utc=KICKOFF - timedelta(hours=3),
    ))
    ledger.append(make_quote(
        quote_id="late",
        quoted_at_utc=KICKOFF - timedelta(hours=1, minutes=1),
        retrieved_at_utc=KICKOFF - timedelta(hours=1),
    ))
    result = ledger.list_quotes(as_of_utc=KICKOFF - timedelta(hours=2))
    assert [q["quote_id"] for q in result] == ["early"]


def test_naive_as_of_timestamp_is_rejected():
    ledger = OddsQuoteLedger()
    with pytest.raises(ValueError, match="timezone-aware"):
        ledger.list_quotes(as_of_utc=datetime(2026, 12, 20, 15, 0))


def test_coverage_report_separates_fresh_and_stale_approved_quotes():
    from datetime import timedelta

    ledger = OddsQuoteLedger()
    cutoff = KICKOFF - timedelta(hours=1)
    ledger.append(make_quote(
        quote_id="fresh", licence_status="approved",
        quoted_at_utc=cutoff - timedelta(minutes=10),
        retrieved_at_utc=cutoff - timedelta(minutes=5),
    ))
    ledger.append(make_quote(
        quote_id="stale", licence_status="approved",
        quoted_at_utc=cutoff - timedelta(hours=3, minutes=1),
        retrieved_at_utc=cutoff - timedelta(hours=3),
    ))
    ledger.append(make_quote(
        quote_id="unapproved", licence_status="pending",
        quoted_at_utc=cutoff - timedelta(minutes=20),
        retrieved_at_utc=cutoff - timedelta(minutes=15),
    ))

    approve(ledger, effective=KICKOFF - timedelta(hours=5))
    report = ledger.coverage_report(
        as_of_utc=cutoff, max_age=timedelta(hours=1)
    )
    assert report["total_quotes"] == 2
    assert report["fresh_quotes"] == 1
    assert report["stale_quotes"] == 1
    assert report["freshness_ratio"] == 0.5
    assert report["fresh_by_bookmaker"] == {"book-a": 1}


def test_coverage_report_handles_empty_sample_and_rejects_invalid_age():
    from datetime import timedelta

    ledger = OddsQuoteLedger()
    report = ledger.coverage_report(
        as_of_utc=KICKOFF - timedelta(hours=1),
        max_age=timedelta(minutes=30),
    )
    assert report["total_quotes"] == 0
    assert report["freshness_ratio"] is None
    with pytest.raises(ValueError, match="positive timedelta"):
        ledger.coverage_report(
            as_of_utc=KICKOFF - timedelta(hours=1),
            max_age=timedelta(0),
        )
