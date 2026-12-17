"""Typed boundary for authenticated, normalized account fixture results.

This module does not authenticate providers or normalize provider-specific JSON.
It makes those responsibilities explicit so an account verifier cannot accept
an ordinary MatchRecord as proof of a final result.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import re
from typing import Protocol

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.result_evidence import VerifiedProviderPayload

_SHA256_RE = re.compile(r"^sha256:[0-9a-f]{64}$")


@dataclass(frozen=True, slots=True)
class AccountAuthenticatedFinalResult:
    """Provider-authenticated evidence normalized against one exact fixture binding.

    Construction validates consistency and evidence shape only. The injected
    provider-specific normalizer remains a security-critical trust boundary:
    it must derive every normalized field from the authenticated raw payload.
    """

    canonical_match_id: str
    competition: str
    home_team: str
    away_team: str
    kickoff_utc: datetime
    final_status: str
    match_record: MatchRecord
    provider_payload: VerifiedProviderPayload

    def __post_init__(self) -> None:
        for name in ("canonical_match_id", "competition", "home_team", "away_team"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be a non-empty string")
            object.__setattr__(self, name, value.strip())
        if self.home_team.casefold() == self.away_team.casefold():
            raise ValueError("home_team and away_team must differ")
        if self.final_status != "FT":
            raise PermissionError("only an explicitly normalized full-time FT result is acceptable")
        if not isinstance(self.match_record, MatchRecord):
            raise ValueError("match_record must be a MatchRecord")
        if not isinstance(self.provider_payload, VerifiedProviderPayload):
            raise PermissionError("provider_payload must be authenticated by HMACResultEvidenceVerifier")
        if self.provider_payload.source_id != self.match_record.source:
            raise PermissionError("normalized source identity does not match authenticated provider identity")
        if not isinstance(self.provider_payload.payload_sha256, str) or not _SHA256_RE.fullmatch(self.provider_payload.payload_sha256):
            raise PermissionError("authenticated provider payload hash is malformed")
        kickoff = self.kickoff_utc
        if not isinstance(kickoff, datetime) or kickoff.tzinfo is None or kickoff.utcoffset() is None:
            raise ValueError("kickoff_utc must be timezone-aware")
        record_kickoff = self.match_record.kickoff_utc
        retrieved_at = self.match_record.retrieved_at_utc
        if (not isinstance(record_kickoff, datetime) or record_kickoff.tzinfo is None
                or record_kickoff.utcoffset() is None):
            raise ValueError("match_record.kickoff_utc must be timezone-aware")
        if (not isinstance(retrieved_at, datetime) or retrieved_at.tzinfo is None
                or retrieved_at.utcoffset() is None):
            raise ValueError("match_record.retrieved_at_utc must be timezone-aware")
        kickoff = kickoff.astimezone(timezone.utc)
        object.__setattr__(self, "kickoff_utc", kickoff)
        identity = (
            self.canonical_match_id,
            self.competition,
            self.home_team,
            self.away_team,
            kickoff,
        )
        record_identity = (
            self.match_record.match_id.strip(),
            self.match_record.competition.strip(),
            self.match_record.home_team.strip(),
            self.match_record.away_team.strip(),
            record_kickoff.astimezone(timezone.utc),
        )
        if identity != record_identity:
            raise PermissionError("normalized result does not exactly match the immutable fixture binding")
        if retrieved_at.astimezone(timezone.utc) < self.provider_payload.verified_at_utc.astimezone(timezone.utc):
            raise PermissionError("normalized retrieval timestamp predates provider authentication")


class AccountFixtureResultNormalizer(Protocol):
    """Provider-specific parser for signed payloads and the immutable fixture binding."""

    def normalize_final_result(
        self,
        *,
        authenticated_payload: VerifiedProviderPayload,
        canonical_match_id: str,
        competition: str,
        home_team: str,
        away_team: str,
        kickoff_utc: datetime,
    ) -> AccountAuthenticatedFinalResult:
        """Return only when the authenticated payload explicitly says the fixture is FT."""
        ...
