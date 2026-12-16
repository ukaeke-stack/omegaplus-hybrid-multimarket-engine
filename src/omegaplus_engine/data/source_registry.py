"""Explicit registry for football data sources and their permitted uses.

No provider is enabled or authorized for a data purpose by default. Terms
approval is an operator-recorded gate, not an automated legal determination.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
import json

_SOURCE_TYPES = {"official_api", "licensed_feed", "public_dataset", "manual"}
_TERMS_STATUSES = {"pending", "approved", "restricted", "expired"}
_PERMITTED_USES = {
    "fixture_ingestion",
    "match_centre_display",
    "historical_training",
    "forecast_features",
    "odds_ingestion",
    "research",
    "independent_benchmark",
}


@dataclass(frozen=True, slots=True)
class DataSource:
    source_id: str
    provider_name: str
    source_type: str
    terms_url: str | None = None
    documentation_url: str | None = None
    notes: str = ""
    enabled: bool = False
    terms_status: str = "pending"
    terms_reviewed_at_utc: str | None = None
    terms_review_reference: str | None = None
    permitted_uses: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.source_id, str) or not self.source_id.strip():
            raise ValueError("source_id cannot be empty")
        if not isinstance(self.provider_name, str) or not self.provider_name.strip():
            raise ValueError("provider_name cannot be empty")
        if self.source_type not in _SOURCE_TYPES:
            raise ValueError(f"unsupported source_type: {self.source_type}")
        if self.terms_status not in _TERMS_STATUSES:
            raise ValueError(f"unsupported terms_status: {self.terms_status}")
        uses = tuple(self.permitted_uses)
        if any(not isinstance(use, str) or not use.strip() for use in uses):
            raise ValueError("permitted_uses must contain non-empty strings")
        if len(uses) != len(set(uses)):
            raise ValueError("permitted_uses must be unique")
        unknown_uses = set(uses) - _PERMITTED_USES
        if unknown_uses:
            raise ValueError(f"unsupported permitted uses: {sorted(unknown_uses)}")
        object.__setattr__(self, "permitted_uses", uses)
        if self.terms_review_reference is not None and (
            not isinstance(self.terms_review_reference, str)
            or not self.terms_review_reference.strip()
        ):
            raise ValueError("terms_review_reference must be a non-empty string")
        if self.terms_reviewed_at_utc is not None:
            if not isinstance(self.terms_reviewed_at_utc, str):
                raise ValueError("terms_reviewed_at_utc must be timezone-aware ISO-8601")
            try:
                reviewed = datetime.fromisoformat(
                    self.terms_reviewed_at_utc.strip().replace("Z", "+00:00")
                )
            except (AttributeError, ValueError) as exc:
                raise ValueError("terms_reviewed_at_utc must be timezone-aware ISO-8601") from exc
            if reviewed.tzinfo is None or reviewed.utcoffset() is None:
                raise ValueError("terms_reviewed_at_utc must include a timezone")
        if self.terms_status == "approved":
            if not self.terms_reviewed_at_utc or not self.terms_review_reference:
                raise ValueError(
                    "approved terms require terms_reviewed_at_utc and terms_review_reference"
                )
            if not uses:
                raise ValueError("approved terms require at least one permitted use")


def load_source_registry(path: str | Path) -> dict[str, DataSource]:
    """Load source definitions from JSON and reject duplicate identifiers."""
    source_path = Path(path)
    payload = json.loads(source_path.read_text(encoding="utf-8"))
    if not isinstance(payload, list):
        raise ValueError("source registry must be a JSON array")

    registry: dict[str, DataSource] = {}
    for index, item in enumerate(payload, start=1):
        if not isinstance(item, dict):
            raise ValueError(f"source entry {index} must be an object")
        values = dict(item)
        raw_uses = values.get("permitted_uses", [])
        if not isinstance(raw_uses, list) or any(not isinstance(use, str) for use in raw_uses):
            raise ValueError(f"source entry {index} permitted_uses must be an array of strings")
        values["permitted_uses"] = tuple(raw_uses)
        source = DataSource(**values)
        if source.source_id in registry:
            raise ValueError(f"duplicate source_id: {source.source_id}")
        registry[source.source_id] = source
    return registry


def enabled_sources(registry: dict[str, DataSource]) -> tuple[DataSource, ...]:
    """Return enabled sources in stable identifier order."""
    return tuple(
        registry[key] for key in sorted(registry) if registry[key].enabled
    )
