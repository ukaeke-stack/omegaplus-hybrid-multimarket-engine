from dataclasses import FrozenInstanceError, replace
from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.odds import OddsQuote


UTC = timezone.utc
KICKOFF = datetime(2026, 12, 20, 18, 0, tzinfo=UTC)


def quote(**overrides):
    values = {
        "quote_id": "q-001",
        "match_id": "match-001",
        "source_id": "licensed-feed-a",
        "bookmaker_id": "bookmaker-a",
        "market_id": "over_2_5",
        "selection": "over",
        "decimal_odds": 1.91,
        "quoted_at_utc": KICKOFF - timedelta(hours=2, minutes=1),
        "retrieved_at_utc": KICKOFF - timedelta(hours=2),
        "kickoff_utc": KICKOFF,
        "source_record_id": "provider-event-001",
        "raw_payload_sha256": "a" * 64,
        "source_terms_reference": "https://provider.example/terms",
        "licence_status": "approved",
        "line": 2.5,
    }
    values.update(overrides)
    return OddsQuote(**values)


def test_valid_quote_is_normalized_to_utc_but_not_self_authorizing():
    item = quote()
    assert item.retrieved_at_utc.tzinfo == UTC
    assert item.is_eligible_for_value_analysis is False


def test_pending_or_rejected_source_is_not_value_eligible():
    assert quote(licence_status="pending").is_eligible_for_value_analysis is False
    assert quote(licence_status="rejected").is_eligible_for_value_analysis is False


@pytest.mark.parametrize("price", [1.0, 0.0, -1.5, float("nan"), float("inf")])
def test_invalid_decimal_odds_are_rejected(price):
    with pytest.raises(ValueError, match="decimal_odds"):
        quote(decimal_odds=price)


def test_timezone_is_required():
    with pytest.raises(ValueError, match="timezone-aware"):
        quote(quoted_at_utc=datetime(2026, 12, 20, 15, 59))


def test_quote_must_be_retrieved_before_kickoff():
    with pytest.raises(ValueError, match="before kickoff"):
        quote(retrieved_at_utc=KICKOFF)


def test_quote_time_cannot_follow_retrieval_time():
    with pytest.raises(ValueError, match="later than"):
        quote(quoted_at_utc=KICKOFF - timedelta(minutes=30))


def test_payload_hash_must_be_sha256():
    with pytest.raises(ValueError, match="SHA-256"):
        quote(raw_payload_sha256="not-a-hash")


def test_quote_is_immutable():
    item = quote()
    with pytest.raises(FrozenInstanceError):
        item.decimal_odds = 2.0


def test_missing_provenance_is_rejected():
    with pytest.raises(ValueError, match="source_terms_reference"):
        quote(source_terms_reference=" ")
