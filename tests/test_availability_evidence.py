from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.data.availability_evidence import AvailabilityEvidence

UTC = timezone.utc
RETRIEVED = datetime(2025, 5, 12, 12, tzinfo=UTC)
CONTENT_HASH = "a" * 64
FEATURE_HASH = "b" * 64


def base(**changes):
    values = dict(
        evidence_id="ev-1",
        match_id="match-1",
        subject="result",
        source_name="Official competition page",
        source_url="https://example.org/match/1",
        evidence_class="ARCHIVE_CAPTURE_UPPER_BOUND",
        retrieved_at_utc=RETRIEVED,
        content_sha256=CONTENT_HASH,
        parser_version="1.1.0",
        archive_capture_at_utc=datetime(2025, 5, 11, 20, tzinfo=UTC),
        review_status="verified",
        reviewed_at_utc=datetime(2025, 5, 12, 13, tzinfo=UTC),
        reviewer_id="reviewer-1",
        observed_home_team="Barcelona",
        observed_away_team="Real Madrid",
        observed_score="4-3",
    )
    values.update(changes)
    return AvailabilityEvidence(**values)


def test_archive_capture_is_an_upper_bound_not_publication_time():
    evidence = base()
    assert evidence.availability_bound_at_utc == datetime(2025, 5, 11, 20, tzinfo=UTC)
    assert evidence.is_usable_by(datetime(2025, 5, 11, 21, tzinfo=UTC))
    assert not evidence.is_usable_by(datetime(2025, 5, 11, 19, tzinfo=UTC))


def test_pending_or_rejected_evidence_is_not_usable():
    assert not base(review_status="pending", reviewed_at_utc=None, reviewer_id=None).is_usable_by(RETRIEVED)
    assert not base(review_status="rejected", reviewed_at_utc=None, reviewer_id=None).is_usable_by(RETRIEVED)


def test_explicit_publication_timestamp_can_prove_availability():
    evidence = base(
        evidence_class="EXPLICIT_PUBLISHED_AT",
        archive_capture_at_utc=None,
        source_published_at_utc=datetime(2025, 5, 11, 18, tzinfo=UTC),
    )
    assert evidence.is_usable_by(datetime(2025, 5, 11, 18, tzinfo=UTC))


def test_provider_processing_time_never_counts_as_publication_evidence():
    evidence = base(
        evidence_class="PROVIDER_PROCESSED_AT_ONLY",
        archive_capture_at_utc=None,
        provider_processed_at_utc=datetime(2025, 5, 11, 18, tzinfo=UTC),
    )
    assert evidence.availability_bound_at_utc is None
    assert not evidence.is_usable_by(RETRIEVED)


def test_unknown_evidence_never_counts_as_available():
    evidence = base(
        evidence_class="UNKNOWN",
        archive_capture_at_utc=None,
        review_status="pending",
        reviewed_at_utc=None,
        reviewer_id=None,
    )
    assert not evidence.is_usable_by(RETRIEVED)


def test_naive_timestamps_are_rejected():
    with pytest.raises(ValueError, match="timezone-aware"):
        base(archive_capture_at_utc=datetime(2025, 5, 11, 20))


def test_capture_cannot_be_after_retrieval():
    with pytest.raises(ValueError, match="cannot be after retrieval"):
        base(archive_capture_at_utc=RETRIEVED + timedelta(seconds=1))


def test_archive_evidence_requires_content_hash_and_human_review_metadata():
    with pytest.raises(ValueError, match="content_sha256"):
        base(content_sha256="bad")
    with pytest.raises(ValueError, match="requires reviewed_at_utc"):
        base(reviewed_at_utc=None)


def test_feature_snapshot_evidence_requires_snapshot_digest():
    with pytest.raises(ValueError, match="requires feature_snapshot_sha256"):
        base(subject="feature_snapshot")
    evidence = base(subject="feature_snapshot", feature_snapshot_sha256=FEATURE_HASH)
    assert evidence.subject == "feature_snapshot"


def test_https_source_url_is_required():
    with pytest.raises(ValueError, match="HTTPS"):
        base(source_url="http://example.org/match/1")


def test_source_url_rejects_embedded_credentials():
    with pytest.raises(ValueError, match="embedded credentials"):
        base(source_url="https://collector:secret@example.org/match/1")


def test_review_timestamp_cannot_precede_evidence_retrieval():
    with pytest.raises(ValueError, match="cannot be before evidence retrieval"):
        base(reviewed_at_utc=datetime(2025, 5, 12, 11, tzinfo=UTC))



def test_verified_result_requires_reviewed_fixture_identity_and_score():
    with pytest.raises(ValueError, match="observed_home_team"):
        base(observed_home_team=None)
    with pytest.raises(ValueError, match="cannot be identical"):
        base(observed_away_team="Barcelona")


def test_evidence_round_trip_preserves_all_fields_and_timestamp_semantics():
    original = base()
    restored = AvailabilityEvidence.from_dict(original.to_dict())
    assert restored == original
    assert restored.availability_bound_at_utc == original.archive_capture_at_utc


def test_evidence_deserializer_rejects_missing_or_unexpected_fields():
    payload = base().to_dict()
    del payload["source_url"]
    with pytest.raises(ValueError, match="missing or unexpected"):
        AvailabilityEvidence.from_dict(payload)
    payload = base().to_dict()
    payload["invented_timestamp"] = "2025-05-11T20:00:00+00:00"
    with pytest.raises(ValueError, match="missing or unexpected"):
        AvailabilityEvidence.from_dict(payload)


def test_evidence_deserializer_rejects_naive_timestamp_strings():
    payload = base().to_dict()
    payload["archive_capture_at_utc"] = "2025-05-11T20:00:00"
    with pytest.raises(ValueError, match="timezone-aware"):
        AvailabilityEvidence.from_dict(payload)



def test_verified_result_requires_parseable_full_time_score():
    with pytest.raises(ValueError, match="full-time score"):
        base(observed_score="Barcelona won")


def test_availability_cutoff_uses_absolute_utc_instant_at_exact_microsecond_boundary():
    bound = datetime(2025, 5, 11, 20, 0, 0, 500000, tzinfo=UTC)
    evidence = base(archive_capture_at_utc=bound)
    assert evidence.is_usable_by(bound)
    assert not evidence.is_usable_by(bound - timedelta(microseconds=1))


def test_availability_cutoff_respects_dst_fallback_fold_as_distinct_instants():
    from zoneinfo import ZoneInfo

    eastern = ZoneInfo("America/New_York")
    first_0130 = datetime(2025, 11, 2, 1, 30, tzinfo=eastern, fold=0)
    second_0130 = datetime(2025, 11, 2, 1, 30, tzinfo=eastern, fold=1)
    evidence = base(
        archive_capture_at_utc=first_0130,
        retrieved_at_utc=datetime(2025, 11, 3, tzinfo=UTC),
        reviewed_at_utc=datetime(2025, 11, 4, tzinfo=UTC),
    )

    assert evidence.is_usable_by(second_0130)
    assert not evidence.is_usable_by(first_0130 - timedelta(microseconds=1))



def test_sport_scope_is_validated_and_round_trips():
    evidence = base(sport_id="football")
    restored = AvailabilityEvidence.from_dict(evidence.to_dict())
    assert restored.sport_id == "football"
    assert restored == evidence


def test_unknown_sport_scope_is_rejected():
    with pytest.raises(ValueError, match="unknown sport_id"):
        base(sport_id="not-a-registered-sport")


def test_legacy_serialized_evidence_remains_explicitly_unscoped():
    payload = base().to_dict()
    payload.pop("sport_id")
    restored = AvailabilityEvidence.from_dict(payload)
    assert restored.sport_id is None
