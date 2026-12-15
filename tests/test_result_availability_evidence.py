from dataclasses import FrozenInstanceError
from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.data.result_availability_evidence import ResultAvailabilityEvidence

UTC = timezone.utc
OBSERVED = datetime(2025, 1, 1, 12, tzinfo=UTC)
RETRIEVED = OBSERVED + timedelta(minutes=5)


def evidence(**overrides):
    values = dict(
        evidence_id="ev-1", match_id="match-1", source_name="Official match centre",
        canonical_url="https://example.org/matches/1",
        observed_at_utc=OBSERVED, timestamp_kind="exact_publication",
        retrieved_at_utc=RETRIEVED, raw_evidence_ref="archive://sha256/abc",
        raw_sha256="a" * 64, parser_version="parser-1", licence_basis="public official record",
    )
    values.update(overrides)
    return ResultAvailabilityEvidence(**values)


def test_pending_evidence_is_not_strictly_eligible():
    item = evidence()
    assert item.strict_observed_eligibility is False


def test_accepted_exact_evidence_requires_adjudication_and_is_eligible():
    item = evidence(
        adjudication_status="accepted", adjudicated_by="reviewer-1",
        adjudicated_at_utc=RETRIEVED + timedelta(minutes=1),
    )
    assert item.strict_observed_eligibility is True


@pytest.mark.parametrize("kind", ["first_seen_upper_bound", "archive_capture_upper_bound"])
def test_upper_bound_evidence_never_counts_as_exact_observed_time(kind):
    item = evidence(
        timestamp_kind=kind, adjudication_status="accepted",
        adjudicated_by="reviewer-1", adjudicated_at_utc=RETRIEVED + timedelta(minutes=1),
    )
    assert item.strict_observed_eligibility is False


@pytest.mark.parametrize("overrides, message", [
    ({"canonical_url": "javascript:alert(1)"}, "absolute HTTP"),
    ({"raw_sha256": "not-a-hash"}, "64 lowercase"),
    ({"observed_at_utc": datetime(2025, 1, 1, 12)}, "timezone-aware"),
    ({"observed_at_utc": RETRIEVED + timedelta(seconds=1)}, "later than retrieved"),
    ({"adjudication_status": "accepted"}, "requires adjudicated_by"),
    ({"adjudication_status": "unknown"}, "unsupported adjudication_status"),
])
def test_invalid_evidence_is_rejected(overrides, message):
    with pytest.raises(ValueError, match=message):
        evidence(**overrides)


def test_evidence_record_is_immutable():
    item = evidence()
    with pytest.raises(FrozenInstanceError):
        item.match_id = "other"
