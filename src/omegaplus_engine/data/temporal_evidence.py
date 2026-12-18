"""Explicit temporal evidence for leakage-controlled football backtests.

A provider publication timestamp is evidence of when the provider says a record
became public. A first-observed timestamp is a conservative, prospective
availability bound recorded by our own immutable ingestion process. Retrieval
of an old bulk file does not make its rows historically available before that
retrieval time.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from urllib.parse import urlparse


def _utc(value: datetime, field: str) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc)


@dataclass(frozen=True, slots=True)
class TemporalEvidence:
    """Temporal facts and their evidence for one fixture/result record."""

    source_record_id: str
    kickoff_at_utc: datetime
    first_observed_at_utc: datetime
    first_observed_by: str
    first_observation_reference: str
    result_published_at_utc: datetime | None = None
    publication_source: str | None = None
    publication_reference: str | None = None

    def __post_init__(self) -> None:
        if not self.source_record_id.strip():
            raise ValueError("source_record_id cannot be empty")
        if not self.first_observed_by.strip():
            raise ValueError("first_observed_by cannot be empty")
        parsed_observation = urlparse(self.first_observation_reference)
        if parsed_observation.scheme != "https" or not parsed_observation.netloc:
            raise ValueError("first_observation_reference must be an HTTPS URL")

        kickoff = _utc(self.kickoff_at_utc, "kickoff_at_utc")
        observed = _utc(self.first_observed_at_utc, "first_observed_at_utc")
        if observed < kickoff:
            raise ValueError("first_observed_at_utc cannot precede kickoff_at_utc")

        if self.result_published_at_utc is None:
            if self.publication_source or self.publication_reference:
                raise ValueError(
                    "publication source/reference require result_published_at_utc"
                )
            return

        published = _utc(
            self.result_published_at_utc, "result_published_at_utc"
        )
        if not self.publication_source or not self.publication_source.strip():
            raise ValueError("publication_source is required with publication timestamp")
        parsed_publication = urlparse(self.publication_reference or "")
        if parsed_publication.scheme != "https" or not parsed_publication.netloc:
            raise ValueError(
                "publication_reference must be an HTTPS URL when publication time is supplied"
            )
        if published < kickoff:
            raise ValueError("result publication cannot precede kickoff")
        if published > observed:
            raise ValueError(
                "provider publication timestamp cannot be later than first observation"
            )

    @property
    def conservative_result_available_at_utc(self) -> datetime:
        """Return a safe availability bound; never backdate to a claimed publication."""
        observed = _utc(self.first_observed_at_utc, "first_observed_at_utc")
        if self.result_published_at_utc is None:
            return observed
        published = _utc(
            self.result_published_at_utc, "result_published_at_utc"
        )
        return max(published, observed)

    def available_by(self, cutoff_utc: datetime) -> bool:
        """Whether this record was conservatively knowable by a UTC cutoff."""
        cutoff = _utc(cutoff_utc, "cutoff_utc")
        return self.conservative_result_available_at_utc <= cutoff
