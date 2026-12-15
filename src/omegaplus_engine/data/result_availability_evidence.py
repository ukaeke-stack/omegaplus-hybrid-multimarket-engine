"""Auditable evidence records for historical result-availability observations.

This module validates provenance metadata. It does not fetch sources, verify
licences, adjudicate observations, or make an unverified timestamp eligible.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import re
from typing import Literal
from urllib.parse import urlparse

TimestampKind = Literal["exact_publication", "first_seen_upper_bound", "archive_capture_upper_bound"]
AdjudicationStatus = Literal["pending", "accepted", "rejected", "conflict"]
LicenceStatus = Literal["pending", "approved", "rejected"]
_SHA256 = re.compile(r"^[0-9a-f]{64}$")


def _aware_utc(value: datetime, field: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be a timezone-aware datetime")
    return value.astimezone(timezone.utc)


@dataclass(frozen=True, slots=True)
class ResultAvailabilityEvidence:
    """One immutable source observation; accepted does not imply source truth."""

    evidence_id: str
    match_id: str
    source_name: str
    canonical_url: str
    observed_at_utc: datetime
    timestamp_kind: TimestampKind
    retrieved_at_utc: datetime
    raw_evidence_ref: str
    raw_sha256: str
    parser_version: str
    licence_basis: str
    licence_status: LicenceStatus = "pending"
    licence_reference: str | None = None
    licence_reviewed_by: str | None = None
    licence_reviewed_at_utc: datetime | None = None
    adjudication_status: AdjudicationStatus = "pending"
    adjudicated_by: str | None = None
    adjudicated_at_utc: datetime | None = None

    def __post_init__(self) -> None:
        for name in ("evidence_id", "match_id", "source_name", "raw_evidence_ref",
                     "parser_version", "licence_basis"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be a non-empty string")
        if not isinstance(self.canonical_url, str):
            raise ValueError("canonical_url must be an absolute HTTP(S) URL")
        parsed = urlparse(self.canonical_url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError("canonical_url must be an absolute HTTP(S) URL")
        observed = _aware_utc(self.observed_at_utc, "observed_at_utc")
        retrieved = _aware_utc(self.retrieved_at_utc, "retrieved_at_utc")
        if observed > retrieved:
            raise ValueError("observed_at_utc cannot be later than retrieved_at_utc")
        object.__setattr__(self, "observed_at_utc", observed)
        object.__setattr__(self, "retrieved_at_utc", retrieved)
        if not isinstance(self.timestamp_kind, str) or self.timestamp_kind not in {
            "exact_publication", "first_seen_upper_bound", "archive_capture_upper_bound"
        }:
            raise ValueError("unsupported timestamp_kind")
        if not isinstance(self.raw_sha256, str) or not _SHA256.fullmatch(self.raw_sha256):
            raise ValueError("raw_sha256 must be 64 lowercase hexadecimal characters")
        if not isinstance(self.licence_status, str) or self.licence_status not in {"pending", "approved", "rejected"}:
            raise ValueError("unsupported licence_status")
        for name in ("licence_reference", "licence_reviewed_by"):
            value = getattr(self, name)
            if value is not None and (not isinstance(value, str) or not value.strip()):
                raise ValueError(f"{name} must be a non-empty string when provided")
        if self.licence_status == "approved":
            if not self.licence_reference or not self.licence_reference.strip():
                raise ValueError("approved licence requires licence_reference")
            if not self.licence_reviewed_by or not self.licence_reviewed_by.strip():
                raise ValueError("approved licence requires licence_reviewed_by")
            if self.licence_reviewed_at_utc is None:
                raise ValueError("approved licence requires licence_reviewed_at_utc")
        if self.licence_reviewed_at_utc is not None:
            reviewed = _aware_utc(self.licence_reviewed_at_utc, "licence_reviewed_at_utc")
            if reviewed < retrieved:
                raise ValueError("licence review cannot precede evidence retrieval")
            object.__setattr__(self, "licence_reviewed_at_utc", reviewed)
        if not isinstance(self.adjudication_status, str) or self.adjudication_status not in {
            "pending", "accepted", "rejected", "conflict"
        }:
            raise ValueError("unsupported adjudication_status")
        if self.adjudication_status == "accepted":
            if not isinstance(self.adjudicated_by, str) or not self.adjudicated_by.strip():
                raise ValueError("accepted evidence requires adjudicated_by")
            if self.adjudicated_at_utc is None:
                raise ValueError("accepted evidence requires adjudicated_at_utc")
        elif self.adjudicated_by is not None and (
            not isinstance(self.adjudicated_by, str) or not self.adjudicated_by.strip()
        ):
            raise ValueError("adjudicated_by must be a non-empty string when provided")
        if self.adjudicated_at_utc is not None:
            adjudicated = _aware_utc(self.adjudicated_at_utc, "adjudicated_at_utc")
            if adjudicated < retrieved:
                raise ValueError("adjudication cannot precede evidence retrieval")
            object.__setattr__(self, "adjudicated_at_utc", adjudicated)

    @property
    def strict_observed_eligibility(self) -> bool:
        """True only for accepted exact-publication evidence, never upper bounds."""
        return (
            self.adjudication_status == "accepted"
            and self.timestamp_kind == "exact_publication"
            and self.adjudicated_at_utc is not None
            and self.licence_status == "approved"
            and self.licence_reference is not None
            and self.licence_reviewed_by is not None
            and self.licence_reviewed_at_utc is not None
        )


def resolve_strict_result_available_at(
    evidence_records: list[ResultAvailabilityEvidence] | tuple[ResultAvailabilityEvidence, ...],
    *,
    match_id: str,
    kickoff_utc: datetime,
) -> datetime | None:
    """Resolve one match's accepted exact-publication time; fail closed on conflict.

    Returns None when no accepted exact observation exists. Any explicitly
    conflicting observation quarantines the match. Multiple accepted exact
    observations must agree exactly; upper-bound observations never qualify.
    """
    if not isinstance(match_id, str) or not match_id.strip():
        raise ValueError("match_id must be a non-empty string")
    if not isinstance(evidence_records, (list, tuple)):
        raise ValueError("evidence_records must be a list or tuple")
    for index, item in enumerate(evidence_records):
        if not isinstance(item, ResultAvailabilityEvidence):
            raise ValueError(
                f"evidence_records[{index}] must be a ResultAvailabilityEvidence"
            )
    kickoff = _aware_utc(kickoff_utc, "kickoff_utc")
    matching = [item for item in evidence_records if item.match_id == match_id]
    if any(item.adjudication_status == "conflict" for item in matching):
        raise ValueError(f"conflicting result-availability evidence for {match_id!r}")
    accepted = [item for item in matching if item.strict_observed_eligibility]
    if not accepted:
        return None
    evidence_ids = [item.evidence_id for item in accepted]
    if len(evidence_ids) != len(set(evidence_ids)):
        raise ValueError(f"duplicate evidence_id for {match_id!r}")
    timestamps = {item.observed_at_utc for item in accepted}
    if len(timestamps) != 1:
        raise ValueError(f"conflicting accepted publication timestamps for {match_id!r}")
    available_at = next(iter(timestamps))
    if available_at < kickoff:
        raise ValueError("result availability cannot precede kickoff")
    return available_at
