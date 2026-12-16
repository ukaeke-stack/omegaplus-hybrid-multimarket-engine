import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.odds.ledger import OddsQuoteLedger
from omegaplus_engine.odds.quotes import OddsQuote
from omegaplus_engine.odds.source_reviews import SourceLicenceReview

UTC = timezone.utc
KICKOFF = datetime(2026, 12, 20, 18, 0, tzinfo=UTC)
TERMS = "https://feed.example/terms-v1"


def quote():
    return OddsQuote(
        quote_id="quote-1", match_id="match-1", source_id="feed-1",
        bookmaker_id="book-1", market_id="over_2_5", selection="over",
        decimal_odds=1.95, quoted_at_utc=KICKOFF - timedelta(hours=2, minutes=1),
        retrieved_at_utc=KICKOFF - timedelta(hours=2), kickoff_utc=KICKOFF,
        source_record_id="event-1", raw_payload_sha256="c" * 64,
        source_terms_reference=TERMS, licence_status="approved",
    )


def review(decision="approved", *, reviewed=None, effective=None, expires=None, terms=TERMS, review_id="r-1"):
    reviewed = reviewed or KICKOFF - timedelta(hours=5)
    effective = effective or reviewed
    return SourceLicenceReview(
        review_id=review_id, source_id="feed-1", decision=decision,
        terms_reference=terms, evidence_reference="audit:review-1",
        reviewer_id="reviewer-1", reviewed_at_utc=reviewed,
        effective_from_utc=effective, expires_at_utc=expires,
    )


def test_quote_status_alone_never_authorizes_value_analysis():
    ledger = OddsQuoteLedger()
    ledger.append(quote())
    assert ledger.list_quotes(eligible_only=True) == []


def test_explicit_review_authorizes_matching_source_terms_at_retrieval_time():
    ledger = OddsQuoteLedger()
    ledger.append(quote())
    ledger.append_source_review(review())
    assert [item["quote_id"] for item in ledger.list_quotes(eligible_only=True)] == ["quote-1"]


def test_later_review_is_not_retroactive():
    ledger = OddsQuoteLedger()
    ledger.append(quote())
    later = KICKOFF - timedelta(hours=1)
    ledger.append_source_review(review(reviewed=later, effective=later))
    assert ledger.list_quotes(eligible_only=True) == []


def test_approval_for_different_terms_does_not_authorize_quote():
    ledger = OddsQuoteLedger()
    ledger.append(quote())
    ledger.append_source_review(review(terms="https://feed.example/terms-v2"))
    assert ledger.list_quotes(eligible_only=True) == []


def test_expired_approval_is_ineligible():
    ledger = OddsQuoteLedger()
    ledger.append(quote())
    ledger.append_source_review(review(expires=KICKOFF - timedelta(hours=3)))
    assert ledger.list_quotes(eligible_only=True) == []


def test_rejection_supersedes_prior_approval():
    ledger = OddsQuoteLedger()
    ledger.append(quote())
    first = review()
    ledger.append_source_review(first)
    rejected_at = KICKOFF - timedelta(hours=3)
    ledger.append_source_review(review("rejected", reviewed=rejected_at, effective=rejected_at, review_id="r-2"))
    assert ledger.list_quotes(eligible_only=True) == []


def test_review_rows_are_append_only(tmp_path):
    ledger = OddsQuoteLedger(tmp_path / "reviews.sqlite")
    ledger.append_source_review(review())
    with sqlite3.connect(ledger.database) as connection:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute("UPDATE source_licence_reviews SET decision='rejected'")
