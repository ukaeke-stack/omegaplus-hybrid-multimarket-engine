from datetime import datetime, timezone

import pytest

from omegaplus_engine.odds.adapters import validate_adapter_batch
from omegaplus_engine.odds.quotes import OddsQuote


class Feed:
    source_id = "feed-a"


def make_quote(**overrides):
    values = {
        "quote_id": "q-1", "match_id": "m-1", "source_id": "feed-a",
        "bookmaker_id": "book-a", "market_id": "over_2_5", "selection": "over",
        "decimal_odds": 1.9,
        "quoted_at_utc": datetime(2026, 12, 20, 10, 0, tzinfo=timezone.utc),
        "retrieved_at_utc": datetime(2026, 12, 20, 10, 1, tzinfo=timezone.utc),
        "kickoff_utc": datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc),
        "source_record_id": "event-1", "raw_payload_sha256": "b" * 64,
        "source_terms_reference": "terms-v1",
    }
    values.update(overrides)
    return OddsQuote(**values)


def test_adapter_accepts_quotes_from_its_own_source():
    assert validate_adapter_batch(Feed(), [make_quote()])[0].quote_id == "q-1"


def test_adapter_rejects_source_identity_spoofing():
    with pytest.raises(ValueError, match="does not match"):
        validate_adapter_batch(Feed(), [make_quote(source_id="other-feed")])


def test_adapter_rejects_duplicate_quote_ids():
    with pytest.raises(ValueError, match="duplicate"):
        validate_adapter_batch(Feed(), [make_quote(), make_quote()])


def test_adapter_rejects_non_quote_output():
    with pytest.raises(ValueError, match="only OddsQuote"):
        validate_adapter_batch(Feed(), [object()])
