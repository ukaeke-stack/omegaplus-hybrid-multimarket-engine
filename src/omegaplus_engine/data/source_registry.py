"""Explicit registry for historical football data sources.

Acquisition enablement is not a licence grant. Separate approvals are required
for model training and commercial use; all approvals default to false.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import json
from typing import Literal


SourcePurpose = Literal["acquisition", "research", "model_training", "commercial_use"]


@dataclass(frozen=True, slots=True)
class DataSource:
    source_id: str
    provider_name: str
    source_type: str
    terms_url: str | None = None
    documentation_url: str | None = None
    notes: str = ""
    enabled: bool = False
    training_approved: bool = False
    commercial_approved: bool = False

    def __post_init__(self) -> None:
        if not self.source_id.strip():
            raise ValueError("source_id cannot be empty")
        if not self.provider_name.strip():
            raise ValueError("provider_name cannot be empty")
        if self.source_type not in {"official_api", "licensed_feed", "public_dataset", "manual"}:
            raise ValueError(f"unsupported source_type: {self.source_type}")
        for name in ("enabled", "training_approved", "commercial_approved"):
            if not isinstance(getattr(self, name), bool):
                raise ValueError(f"{name} must be a boolean")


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
    """Return acquisition-enabled sources in stable identifier order."""
    return tuple(registry[key] for key in sorted(registry) if registry[key].enabled)


def require_source_permission(source: DataSource, purpose: SourcePurpose) -> None:
    """Fail closed unless the source has the approval required for this purpose.

    'research' means internal inspection/analysis only. It does not authorize
    training or commercial redistribution. 'commercial_use' is deliberately
    separate from 'model_training' so one approval cannot imply the other.
    """
    if purpose not in {"acquisition", "research", "model_training", "commercial_use"}:
        raise ValueError(f"unsupported source purpose: {purpose}")
    if not source.enabled:
        raise PermissionError(f"source {source.source_id!r} is disabled")
    if purpose == "model_training" and not source.training_approved:
        raise PermissionError(f"source {source.source_id!r} is not approved for model training")
    if purpose == "commercial_use" and not source.commercial_approved:
        raise PermissionError(f"source {source.source_id!r} is not approved for commercial use")
