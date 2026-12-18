from datetime import datetime, timezone

import pytest

from omegaplus_engine.data.temporal_evidence import TemporalEvidence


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


def test_bulk_archive_is_not_backdated_before_first_observation():
    record = evidence()
    assert record.conservative_result_available_at_utc == dt("2026-12-16T00:00:00Z")
    assert not record.available_by(dt("2025-01-01T00:00:00Z"))
    assert record.available_by(dt("2026-12-16T00:00:00Z"))


def test_publication_time_does_not_override_later_first_observation():
    record = evidence(
        result_published_at_utc=dt("2024-08-01T17:05:00Z"),
        publication_source="Official league match centre",
        publication_reference="https://league.example/results/123",
    )
    assert record.conservative_result_available_at_utc == dt("2026-12-16T00:00:00Z")


def test_publication_after_first_observation_is_rejected():
    with pytest.raises(ValueError, match="later than first observation"):
        evidence(
            result_published_at_utc=dt("2026-12-17T00:00:00Z"),
            publication_source="Official source",
            publication_reference="https://league.example/results/123",
        )


def test_naive_timestamp_and_pre_kickoff_observation_are_rejected():
    with pytest.raises(ValueError, match="timezone-aware"):
        evidence(kickoff_at_utc=datetime(2024, 8, 1, 15, 0))
    with pytest.raises(ValueError, match="cannot precede kickoff"):
        evidence(first_observed_at_utc=dt("2024-08-01T14:59:00Z"))


def test_publication_metadata_requires_timestamp_and_https_evidence():
    with pytest.raises(ValueError, match="require result_published_at_utc"):
        evidence(publication_source="League", publication_reference="https://league.example/x")
    with pytest.raises(ValueError, match="HTTPS URL"):
        evidence(first_observation_reference="http://archive.example/123")
