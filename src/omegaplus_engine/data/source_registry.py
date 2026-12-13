"""Explicit registry for historical football data sources.

No provider is enabled by default. Enabling a source requires explicit licence,
attribution, commercial-use and redistribution metadata to be reviewed.
"""
from __future__ import annotations
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from urllib.parse import urlparse
import json


@dataclass(frozen=True, slots=True)
class DataSource:
    source_id: str
    provider_name: str
    source_type: str
    terms_url: str | None = None
    documentation_url: str | None = None
    notes: str = ""
    enabled: bool = False
    publisher: str | None = None
    dataset_url: str | None = None
    license_id: str | None = None
    attribution: str | None = None
    commercial_use_allowed: bool | None = None
    redistribution_policy: str | None = None
    terms_reviewed_on: str | None = None

    def __post_init__(self) -> None:
        for field in ("source_id", "provider_name", "source_type"):
            value = getattr(self, field)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{field} must be a non-empty string")
        if self.source_type not in {"official_api", "licensed_feed", "public_dataset", "manual"}:
            raise ValueError(f"unsupported source_type: {self.source_type}")
        if type(self.enabled) is not bool:
            raise ValueError("enabled must be a boolean")
        if self.commercial_use_allowed is not None and type(self.commercial_use_allowed) is not bool:
            raise ValueError("commercial_use_allowed must be a boolean or null")
        for field in ("terms_url", "documentation_url", "dataset_url"):
            value = getattr(self, field)
            if value is not None:
                if not isinstance(value, str):
                    raise ValueError(f"{field} must be a string URL")
                parsed = urlparse(value)
                if parsed.scheme not in {"http", "https"} or not parsed.netloc:
                    raise ValueError(f"{field} must be an absolute HTTP(S) URL")
        if self.terms_reviewed_on is not None:
            if not isinstance(self.terms_reviewed_on, str):
                raise ValueError("terms_reviewed_on must be an ISO date string")
            try:
                date.fromisoformat(self.terms_reviewed_on)
            except ValueError as exc:
                raise ValueError("terms_reviewed_on must be an ISO date") from exc
        if self.enabled:
            required = ("license_id", "attribution", "redistribution_policy", "terms_reviewed_on")
            missing = [
                field for field in required
                if not isinstance(getattr(self, field), str) or not getattr(self, field).strip()
            ]
            if self.commercial_use_allowed is None:
                missing.append("commercial_use_allowed")
            if missing:
                raise ValueError("enabled source requires reviewed licence metadata: " + ", ".join(missing))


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
        source = DataSource(**item)
        if source.source_id in registry:
            raise ValueError(f"duplicate source_id: {source.source_id}")
        registry[source.source_id] = source
    return registry


def enabled_sources(registry: dict[str, DataSource]) -> tuple[DataSource, ...]:
    """Return enabled sources in stable identifier order."""
    return tuple(registry[key] for key in sorted(registry) if registry[key].enabled)
