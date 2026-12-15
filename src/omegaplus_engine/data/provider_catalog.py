"""Evidence-gated catalog of football data-provider capabilities.

Provider capability declarations describe what has been documented or verified;
they never grant acquisition, training, or commercial-use permission. Those
decisions remain enforced by source_registry.require_source_permission.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import json

PROVIDER_KINDS = {"livescore_platform", "data_api", "official_competition", "historical_dataset"}
DATA_DOMAINS = {
    "fixtures", "results", "live_scores", "match_events", "team_statistics",
    "player_statistics", "lineups", "injuries_suspensions", "standings",
    "historical_seasons", "pre_match_odds", "in_play_odds", "news",
}
DELIVERY_MODES = {"rest_api", "websocket", "web_feed", "csv_download", "manual"}
EVIDENCE_STATES = {"unknown", "documented", "verified"}
REVIEW_STATES = {"not_reviewed", "pending", "approved", "restricted"}


@dataclass(frozen=True, slots=True)
class ProviderProfile:
    """Provider facts and evidence state, deliberately separate from permissions."""

    source_id: str
    provider_kind: str
    data_domains: tuple[str, ...] = ()
    delivery_modes: tuple[str, ...] = ()
    historical_depth: str = "unknown"
    live_data: str = "unknown"
    competition_coverage: str = "unknown"
    terms_review: str = "not_reviewed"
    evidence_refs: tuple[str, ...] = ()
    notes: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.source_id, str) or not self.source_id.strip():
            raise ValueError("source_id cannot be empty")
        if self.provider_kind not in PROVIDER_KINDS:
            raise ValueError(f"unsupported provider_kind: {self.provider_kind}")
        for field, allowed in (
            ("data_domains", DATA_DOMAINS),
            ("delivery_modes", DELIVERY_MODES),
        ):
            values = getattr(self, field)
            if len(set(values)) != len(values):
                raise ValueError(f"{field} must not contain duplicates")
            if not all(isinstance(value, str) and value in allowed for value in values):
                raise ValueError(f"{field} contains an unsupported value")
        for field in ("historical_depth", "live_data", "competition_coverage"):
            if getattr(self, field) not in EVIDENCE_STATES:
                raise ValueError(f"unsupported {field}: {getattr(self, field)}")
        if self.terms_review not in REVIEW_STATES:
            raise ValueError(f"unsupported terms_review: {self.terms_review}")
        if len(set(self.evidence_refs)) != len(self.evidence_refs):
            raise ValueError("evidence_refs must not contain duplicates")
        if not all(isinstance(ref, str) and ref.strip() for ref in self.evidence_refs):
            raise ValueError("evidence_refs must contain non-empty strings")
        if any(state == "verified" for state in (
            self.historical_depth, self.live_data, self.competition_coverage
        )) and not self.evidence_refs:
            raise ValueError("verified provider claims require evidence_refs")


def load_provider_catalog(
    path: str | Path, *, known_source_ids: set[str]
) -> dict[str, ProviderProfile]:
    """Load profiles and reject unknown sources, malformed arrays and duplicates."""
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(payload, list):
        raise ValueError("provider catalog must be a JSON array")
    result: dict[str, ProviderProfile] = {}
    tuple_fields = ("data_domains", "delivery_modes", "evidence_refs")
    for index, raw in enumerate(payload, start=1):
        if not isinstance(raw, dict):
            raise ValueError(f"provider entry {index} must be an object")
        item = dict(raw)
        for field in tuple_fields:
            if field in item:
                if not isinstance(item[field], list):
                    raise ValueError(f"{field} must be an array")
                item[field] = tuple(item[field])
        profile = ProviderProfile(**item)
        if profile.source_id not in known_source_ids:
            raise ValueError(f"unknown source_id: {profile.source_id}")
        if profile.source_id in result:
            raise ValueError(f"duplicate source_id: {profile.source_id}")
        result[profile.source_id] = profile
    return dict(sorted(result.items()))


def summarize_provider_catalog(
    profiles: dict[str, ProviderProfile],
) -> dict[str, object]:
    """Return deterministic capability and evidence-state counts."""
    domain_counts = {domain: 0 for domain in sorted(DATA_DOMAINS)}
    states = {state: 0 for state in sorted(EVIDENCE_STATES)}
    for profile in profiles.values():
        for domain in profile.data_domains:
            domain_counts[domain] += 1
        for state in (
            profile.historical_depth, profile.live_data, profile.competition_coverage
        ):
            states[state] += 1
    return {
        "provider_count": len(profiles),
        "data_domain_provider_counts": domain_counts,
        "capability_evidence_state_counts": states,
        "terms_review_states": {
            state: sum(p.terms_review == state for p in profiles.values())
            for state in sorted(REVIEW_STATES)
        },
    }
