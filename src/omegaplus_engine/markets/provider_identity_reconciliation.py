"""Conservative provider identity reconciliation suggestions.

This module never merges or rewrites provider identities. It emits explainable
review suggestions from exact host and normalized-name signals only.
"""
from __future__ import annotations

from dataclasses import dataclass
from difflib import SequenceMatcher
import re
from urllib.parse import urlparse

from .provider_sources import ProviderSourceCandidate


@dataclass(frozen=True, slots=True)
class ProviderIdentitySuggestion:
    left_provider_id: str
    right_provider_id: str
    classification: str
    signals: tuple[str, ...]
    requires_human_review: bool = True
    automatic_merge_allowed: bool = False


def _host(url: str) -> str:
    return (urlparse(url).hostname or "").lower().rstrip(".")


def _name(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", value.casefold())


def suggest_provider_identity_matches(
    candidates: tuple[ProviderSourceCandidate, ...],
    *,
    name_similarity_threshold: float = 0.92,
) -> tuple[ProviderIdentitySuggestion, ...]:
    """Return review leads; do not infer legal identity or auto-merge."""
    if not isinstance(candidates, tuple):
        raise TypeError("candidates must be a tuple")
    if not 0.0 <= name_similarity_threshold <= 1.0:
        raise ValueError("name similarity threshold must be between zero and one")
    ids: set[str] = set()
    for item in candidates:
        if not isinstance(item, ProviderSourceCandidate):
            raise TypeError("all entries must be ProviderSourceCandidate")
        if item.provider_id in ids:
            raise ValueError("duplicate provider IDs are not reconciliation candidates")
        ids.add(item.provider_id)

    suggestions: list[ProviderIdentitySuggestion] = []
    ordered = sorted(candidates, key=lambda item: item.provider_id)
    for index, left in enumerate(ordered):
        for right in ordered[index + 1:]:
            if left.provider_id == right.provider_id:
                continue
            signals: list[str] = []
            left_hosts = {
                _host(left.official_api_documentation),
                _host(left.terms_reference),
            }
            right_hosts = {
                _host(right.official_api_documentation),
                _host(right.terms_reference),
            }
            left_hosts.discard("")
            right_hosts.discard("")
            if left_hosts & right_hosts:
                signals.append("shared_official_documentation_or_terms_host")
            similarity = SequenceMatcher(
                None, _name(left.display_name), _name(right.display_name)
            ).ratio()
            if similarity >= name_similarity_threshold:
                signals.append("high_display_name_similarity")
            if not signals:
                continue
            classification = (
                "strong_review_candidate"
                if "shared_official_documentation_or_terms_host" in signals
                and "high_display_name_similarity" in signals
                else "possible_alias_review"
            )
            suggestions.append(ProviderIdentitySuggestion(
                left_provider_id=left.provider_id,
                right_provider_id=right.provider_id,
                classification=classification,
                signals=tuple(signals),
            ))
    return tuple(suggestions)
