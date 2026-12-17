from dataclasses import replace
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json

import pytest

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.result_evidence import HMACResultEvidenceVerifier
from omegaplus_engine.strategy.account_final_result_evidence import (
    AccountAuthenticatedFinalResult,
)

NOW = datetime(2026, 12, 17, 9, 0, tzinfo=timezone.utc)
SECRET = b"x" * 32


def authenticated_payload():
    raw = json.dumps({"status": "FT", "home": "Alpha", "away": "Beta"}).encode()
    timestamp = str(int(NOW.timestamp()))
    signature = hmac.new(SECRET, timestamp.encode() + b"." + raw, hashlib.sha256).hexdigest()
    return HMACResultEvidenceVerifier({("provider-a", "key-1"): SECRET}).verify(
        source_id="provider-a",
        key_id="key-1",
        timestamp=timestamp,
        signature_hex=signature,
        raw_body=raw,
        now=NOW,
    )


def record(source="provider-a"):
    return MatchRecord(
        match_id="fixture-1",
        kickoff_utc=NOW - timedelta(hours=2),
        competition="League One",
        home_team="Alpha",
        away_team="Beta",
        home_goals=2,
        away_goals=1,
        source=source,
        retrieved_at_utc=NOW,
    )


def evidence(**overrides):
    values = {
        "canonical_match_id": "fixture-1",
        "competition": "League One",
        "home_team": "Alpha",
        "away_team": "Beta",
        "kickoff_utc": NOW - timedelta(hours=2),
        "final_status": "FT",
        "match_record": record(),
        "provider_payload": authenticated_payload(),
    }
    values.update(overrides)
    return AccountAuthenticatedFinalResult(**values)


def test_accepts_authenticated_payload_and_exact_bound_fixture():
    item = evidence()
    assert item.final_status == "FT"
    assert item.provider_payload.source_id == "provider-a"


@pytest.mark.parametrize("status", ["", "LIVE", "HT", "AET", "PEN", "POSTPONED", "FT "])
def test_rejects_any_status_other_than_exact_ft(status):
    with pytest.raises(PermissionError, match="FT"):
        evidence(final_status=status)


def test_rejects_fixture_identity_or_orientation_mismatch():
    with pytest.raises(PermissionError, match="fixture binding"):
        evidence(home_team="Beta", away_team="Alpha")


def test_rejects_source_identity_mismatch():
    with pytest.raises(PermissionError, match="source identity"):
        evidence(match_record=record(source="provider-b"))


def test_rejects_plain_match_record_without_authenticated_payload():
    with pytest.raises(PermissionError, match="authenticated"):
        evidence(provider_payload=object())


def test_rejects_retrieval_timestamp_before_authentication():
    with pytest.raises(PermissionError, match="predates"):
        evidence(match_record=replace(record(), retrieved_at_utc=NOW - timedelta(seconds=1)))
