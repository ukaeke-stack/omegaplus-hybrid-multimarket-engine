"""Explicit registry for historical football data sources.

No provider is enabled by default. A source must be reviewed and configured
before ingestion so provenance and permitted use remain auditable.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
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

    def __post_init__(self) -> None:
        if not self.source_id.strip():
            raise ValueError("source_id cannot be empty")
        if not self.provider_name.strip():
            raise ValueError("provider_name cannot be empty")
        if self.source_type not in {"official_api", "licensed_feed", "public_dataset", "manual"}:
            raise ValueError(f"unsupported source_type: {self.source_type}")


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
    return tuple(
        registry[key] for key in sorted(registry) if registry[key].enabled
    )