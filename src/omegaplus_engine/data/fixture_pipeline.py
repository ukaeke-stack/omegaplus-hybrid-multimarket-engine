"""Registered provider adapter boundary for canonical fixture observations."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Protocol, runtime_checkable

from omegaplus_engine.data.fixture_store import FixtureStore
from omegaplus_engine.data.source_registry import load_source_registry


@runtime_checkable
class FixtureSourceAdapter(Protocol):
    """Provider-specific adapter returning normalized, provenance-complete fixtures."""

    source_id: str

    def fetch_fixtures(self) -> list[Mapping[str, Any]]:
        """Fetch and normalize one provider response; never fabricate missing fields."""


@dataclass(frozen=True, slots=True)
class FixtureImportResult:
    source_id: str
    fixture_count: int
    observation_ids: tuple[str, ...]
    verified_count: int


def import_registered_fixtures(
    adapter: FixtureSourceAdapter,
    registry_path: str,
    store: FixtureStore,
) -> FixtureImportResult:
    """Import one enabled registered source as an atomic append-only batch."""
    source_id = getattr(adapter, "source_id", None)
    if not isinstance(source_id, str) or not source_id.strip():
        raise ValueError("adapter source_id must be non-empty")
    registry = load_source_registry(registry_path)
    source = registry.get(source_id)
    if source is None:
        raise ValueError(f"fixture source is not registered: {source_id}")
    if not source.enabled:
        raise ValueError(f"fixture source is disabled: {source_id}")

    if source.terms_status != "approved":
        raise ValueError(f"fixture source terms are not approved: {source_id}")
    if "fixture_ingestion" not in source.permitted_uses:
        raise ValueError(f"fixture ingestion is not an approved use for source: {source_id}")

    records = adapter.fetch_fixtures()
    if not isinstance(records, list) or not records:
        raise ValueError("fixture adapter returned no fixture records")
    for index, record in enumerate(records, start=1):
        if not isinstance(record, Mapping):
            raise ValueError(f"fixture record {index} must be an object")
        provenance = record.get("source")
        if not isinstance(provenance, Mapping):
            raise ValueError(f"fixture record {index} has no source provenance")
        if provenance.get("source_id") != source.source_id:
            raise ValueError(f"fixture record {index} has mismatched source_id")
        if provenance.get("provider") != source.provider_name:
            raise ValueError(f"fixture record {index} has mismatched provider name")

    observation_ids = store.record_observations(records)
    return FixtureImportResult(
        source_id=source.source_id,
        fixture_count=len(records),
        observation_ids=observation_ids,
        verified_count=sum(record.get("verified") is True for record in records),
    )
