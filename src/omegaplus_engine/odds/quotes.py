"""Immutable, provenance-bound pre-match odds quote records."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Literal

LicenceStatus = Literal["pending", "approved", "rejected"]
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


def _utc(value: datetime, field: str) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc)


@dataclass(frozen=True, slots=True)
class OddsQuote:
    """One immutable bookmaker price observation for one fixture selection.

    Quote-level licence_status is only a declared source state. Authoritative
    eligibility is checked against persisted source-review history in the ledger.
    Recording a quote never authorizes bet placement.
    """

    quote_id: str
    match_id: str
    source_id: str
    bookmaker_id: str
    market_id: str
    selection: str
    decimal_odds: float
    quoted_at_utc: datetime
    retrieved_at_utc: datetime
    kickoff_utc: datetime
    source_record_id: str
    raw_payload_sha256: str
    source_terms_reference: str
    licence_status: LicenceStatus = "pending"
    line: float | None = None

    def __post_init__(self) -> None:
        required = (
            "quote_id",
            "match_id",
            "source_id",
            "bookmaker_id",
            "market_id",
            "selection",
            "source_record_id",
            "source_terms_reference",
        )
        for field in required:
            value = getattr(self, field)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{field} must be a non-empty string")

        if isinstance(self.decimal_odds, bool) or not isinstance(
            self.decimal_odds, (int, float)
        ):
            raise ValueError("decimal_odds must be numeric")
        if not math.isfinite(self.decimal_odds) or self.decimal_odds <= 1.0:
            raise ValueError("decimal_odds must be finite and greater than 1.0")

        if self.line is not None and (
            isinstance(self.line, bool)
            or not isinstance(self.line, (int, float))
            or not math.isfinite(self.line)
        ):
            raise ValueError("line must be a finite number when supplied")

        if self.licence_status not in {"pending", "approved", "rejected"}:
            raise ValueError("licence_status must be pending, approved or rejected")
        if not _SHA256_RE.fullmatch(self.raw_payload_sha256):
            raise ValueError("raw_payload_sha256 must be a lowercase SHA-256 digest")

        quoted = _utc(self.quoted_at_utc, "quoted_at_utc")
        retrieved = _utc(self.retrieved_at_utc, "retrieved_at_utc")
        kickoff = _utc(self.kickoff_utc, "kickoff_utc")
        if quoted > retrieved:
            raise ValueError("quoted_at_utc cannot be later than retrieved_at_utc")
        if retrieved >= kickoff:
            raise ValueError("pre-match quote retrieval must occur before kickoff")

        object.__setattr__(self, "quoted_at_utc", quoted)
        object.__setattr__(self, "retrieved_at_utc", retrieved)
        object.__setattr__(self, "kickoff_utc", kickoff)

    @property
    def is_eligible_for_value_analysis(self) -> bool:
        """Standalone quote records cannot prove authoritative source approval.

        Use OddsQuoteLedger.list_quotes(eligible_only=True), which checks the
        append-only source review history at the quote retrieval timestamp.
        """
        return False
