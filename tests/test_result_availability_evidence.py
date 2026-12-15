from dataclasses import FrozenInstanceError
from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.data.result_availability_evidence import (
    ResultAvailabilityEvidence,
    resolve_strict_result_available_at,
)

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


def accepted_evidence(**overrides):
    values = dict(
        adjudication_status="accepted", adjudicated_by="reviewer-1",
        adjudicated_at_utc=RETRIEVED + timedelta(minutes=1),
        licence_status="approved", licence_reference="licence-review:case-1",
        licence_reviewed_by="licence-reviewer-1",
        licence_reviewed_at_utc=RETRIEVED + timedelta(minutes=2),
    )
    values.update(overrides)
    return evidence(**values)


def test_pending_evidence_is_not_strictly_eligible():
    assert evidence().strict_observed_eligibility is False


def test_accepted_exact_evidence_requires_adjudication_and_is_eligible():
    assert accepted_evidence().strict_observed_eligibility is True


def test_accepted_evidence_without_licence_approval_is_ineligible():
    item = accepted_evidence(licence_status="pending", licence_reference=None,
                             licence_reviewed_by=None, licence_reviewed_at_utc=None)
    assert item.strict_observed_eligibility is False


@pytest.mark.parametrize("kind", ["first_seen_upper_bound", "archive_capture_upper_bound"])
def test_upper_bound_evidence_never_counts_as_exact_observed_time(kind):
    item = accepted_evidence(timestamp_kind=kind)
    assert item.strict_observed_eligibility is False


@pytest.mark.parametrize("overrides, message", [
    ({"canonical_url": "javascript:alert(1)"}, "absolute HTTP"),
    ({"canonical_url": None}, "absolute HTTP"),
    ({"canonical_url": 42}, "absolute HTTP"),
    ({"raw_sha256": "not-a-hash"}, "64 lowercase"),
    ({"observed_at_utc": datetime(2025, 1, 1, 12)}, "timezone-aware"),
    ({"observed_at_utc": RETRIEVED + timedelta(seconds=1)}, "later than retrieved"),
    ({"adjudication_status": "accepted"}, "requires adjudicated_by"),
    ({"adjudication_status": []}, "unsupported adjudication_status"),
    ({"timestamp_kind": []}, "unsupported timestamp_kind"),
    ({"adjudicated_by": 123}, "adjudicated_by must be a non-empty string"),
    ({"licence_status": "approved"}, "approved licence requires licence_reference"),
    ({"licence_status": "unknown"}, "unsupported licence_status"),
])
def test_invalid_evidence_is_rejected(overrides, message):
    with pytest.raises(ValueError, match=message):
        evidence(**overrides)


def test_evidence_record_is_immutable():
    item = evidence()
    with pytest.raises(FrozenInstanceError):
        item.match_id = "other"


def test_resolver_returns_only_adjudicated_exact_publication_time():
    item = accepted_evidence()
    assert resolve_strict_result_available_at(
        [item], match_id="match-1", kickoff_utc=OBSERVED - timedelta(hours=2)
    ) == OBSERVED


def test_resolver_ignores_unknown_and_upper_bound_observations():
    pending = evidence()
    upper = accepted_evidence(timestamp_kind="archive_capture_upper_bound")
    assert resolve_strict_result_available_at(
        [pending, upper], match_id="match-1", kickoff_utc=OBSERVED - timedelta(hours=1)
    ) is None


def test_resolver_quarantines_explicit_conflict():
    conflict = evidence(adjudication_status="conflict")
    with pytest.raises(ValueError, match="conflicting result-availability"):
        resolve_strict_result_available_at(
            [conflict], match_id="match-1", kickoff_utc=OBSERVED - timedelta(hours=1)
        )


def test_resolver_rejects_disagreeing_accepted_publication_times():
    first = accepted_evidence()
    second = accepted_evidence(
        evidence_id="ev-2", observed_at_utc=OBSERVED + timedelta(seconds=30),
        retrieved_at_utc=RETRIEVED + timedelta(seconds=30),
        adjudicated_at_utc=RETRIEVED + timedelta(minutes=2),
    )
    with pytest.raises(ValueError, match="conflicting accepted publication"):
        resolve_strict_result_available_at(
            [first, second], match_id="match-1", kickoff_utc=OBSERVED - timedelta(hours=1)
        )


def test_resolver_rejects_availability_before_kickoff():
    item = accepted_evidence()
    with pytest.raises(ValueError, match="cannot precede kickoff"):
        resolve_strict_result_available_at(
            [item], match_id="match-1", kickoff_utc=OBSERVED + timedelta(seconds=1)
        )


def test_resolver_does_not_mix_different_matches():
    other = accepted_evidence(match_id="another-match")
    assert resolve_strict_result_available_at(
        [other], match_id="match-1", kickoff_utc=OBSERVED - timedelta(hours=1)
    ) is None


def test_resolver_rejects_non_sequence_evidence_input():
    with pytest.raises(ValueError, match="list or tuple"):
        resolve_strict_result_available_at(
            None, match_id="match-1", kickoff_utc=OBSERVED - timedelta(hours=1)
        )


def test_resolver_rejects_malformed_evidence_items():
    with pytest.raises(ValueError, match=r"evidence_records\[0\]"):
        resolve_strict_result_available_at(
            [object()], match_id="match-1", kickoff_utc=OBSERVED - timedelta(hours=1)
        )
