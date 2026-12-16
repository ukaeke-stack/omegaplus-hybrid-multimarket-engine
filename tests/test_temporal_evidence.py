from datetime import datetime, timezone

import pytest

from omegaplus_engine.data.temporal_evidence import TemporalEvidence

UTC = timezone.utc


def dt(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def evidence(**overrides):
    values = {
        "source_record_id": "provider-match-123",
        "kickoff_at_utc": dt("2024-08-01T15:00:00Z"),
        "first_observed_at_utc": dt("2026-12-16T00:00:00Z"),
        "first_observed_by": "omegaplus-ingestor/1.0",
        "first_observation_reference": "https://archive.example/observations/123",
    }
    values.update(overrides)
    return TemporalEvidence(**values)


def test_bulk_historical_record_is_not_available_before_first_observation():
    record = evidence()
    assert record.conservative_result_available_at_utc == dt("2026-12-16T00:00:00Z")
    assert not record.available_by(dt("2025-01-01T00:00:00Z"))
    assert record.available_by(dt("2026-12-16T00:00:00Z"))


def test_provider_publication_timestamp_requires_independent_evidence_reference():
    record = evidence(
        result_published_at_utc=dt("2024-08-01T17:05:00Z"),
        publication_source="Official league match centre",
        publication_reference="https://league.example/results/123",
    )
    # First observation is later, so it is the conservative bound.
    assert record.conservative_result_available_at_utc == dt("2026-12-16T00:00:00Z")


def test_publication_timestamp_cannot_be_after_first_observation():
    with pytest.raises(ValueError, match="later than first observation"):
        evidence(
            result_published_at_utc=dt("2026-12-17T00:00:00Z"),
            publication_source="Official source",
            publication_reference="https://league.example/results/123",
        )


def test_naive_timestamps_are_rejected():
    with pytest.raises(ValueError, match="timezone-aware"):
        evidence(kickoff_at_utc=datetime(2024, 8, 1, 15, 0))


def test_observation_before_kickoff_is_rejected():
    with pytest.raises(ValueError, match="cannot precede kickoff"):
        evidence(first_observed_at_utc=dt("2024-08-01T14:59:00Z"))


def test_publication_metadata_without_timestamp_is_rejected():
    with pytest.raises(ValueError, match="require result_published_at_utc"):
        evidence(publication_source="League", publication_reference="https://league.example/x")


def test_invalid_evidence_urls_are_rejected():
    with pytest.raises(ValueError, match="HTTPS URL"):
        evidence(first_observation_reference="http://archive.example/123")
