"""Evidence-backed discovery registry for potential football data providers.

Discovery never enables acquisition. Each candidate remains unapproved until
coverage, contract, licensing, retention, rate limits and operational behavior
are independently reviewed and explicitly approved.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import json
from typing import Iterable
from urllib.parse import urlsplit


REVIEW_GATES = (
    "coverage_verified",
    "historical_depth_verified",
    "api_documentation_reviewed",
    "pricing_and_rate_limits_verified",
    "acquisition_terms_approved",
    "retention_terms_approved",
    "model_training_rights_approved",
    "commercial_rights_approved",
    "security_review_passed",
)


@dataclass(frozen=True, slots=True)
class ProviderCandidate:
    provider_id: str
    display_name: str
    category: str
    website_url: str
    documentation_url: str
    coverage_url: str
    evidence_summary: str
    evidence_checked_at: str
    claims: tuple[str, ...]
    review_status: str = "candidate"
    coverage_verified: bool = False
    historical_depth_verified: bool = False
    api_documentation_reviewed: bool = False
    pricing_and_rate_limits_verified: bool = False
    acquisition_terms_approved: bool = False
    retention_terms_approved: bool = False
    model_training_rights_approved: bool = False
    commercial_rights_approved: bool = False
    security_review_passed: bool = False

    def __post_init__(self) -> None:
        for field in ("provider_id", "display_name", "evidence_summary", "evidence_checked_at"):
            if not getattr(self, field).strip():
                raise ValueError(f"{field} must be non-empty")
        if self.review_status not in {"candidate", "under_review", "approved", "rejected"}:
            raise ValueError("invalid review_status")
        for field in ("website_url", "documentation_url", "coverage_url"):
            parsed = urlsplit(getattr(self, field))
            if parsed.scheme != "https" or not parsed.netloc:
                raise ValueError(f"{field} must be an absolute HTTPS URL")
        if any(not claim.strip() for claim in self.claims):
            raise ValueError("claims cannot contain empty values")
        if self.review_status == "approved" and not all(
            getattr(self, gate) for gate in REVIEW_GATES
        ):
            raise ValueError("provider cannot be approved while any review gate is incomplete")

    @property
    def ready_for_acquisition_review(self) -> bool:
        """True only when every evidence, legal, operational and security gate passes."""
        return self.review_status == "approved" and all(
            getattr(self, gate) for gate in REVIEW_GATES
        )


def load_provider_candidates(path: str | Path) -> dict[str, ProviderCandidate]:
    """Load candidate records; duplicate IDs and malformed entries fail closed."""
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(payload, list):
        raise ValueError("provider candidate catalog must be a JSON array")
    candidates: dict[str, ProviderCandidate] = {}
    for index, item in enumerate(payload, start=1):
        if not isinstance(item, dict):
            raise ValueError(f"candidate entry {index} must be an object")
        item = dict(item)
        item["claims"] = tuple(item.get("claims", ()))
        candidate = ProviderCandidate(**item)
        if candidate.provider_id in candidates:
            raise ValueError(f"duplicate provider_id: {candidate.provider_id}")
        candidates[candidate.provider_id] = candidate
    return candidates


def acquisition_review_queue(
    candidates: Iterable[ProviderCandidate],
) -> tuple[ProviderCandidate, ...]:
    """Return non-rejected candidates in stable order; never grants permission."""
    return tuple(sorted(
        (candidate for candidate in candidates if candidate.review_status in {"candidate", "under_review"}),
        key=lambda candidate: candidate.provider_id,
    ))
