"""Provider adapter bridges for the guarded canonical ingestion coordinator.

These factories bind existing strict parsers to registered source identities.
They do not fetch remote data, infer licence permissions, or invent mappings.
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Callable

from omegaplus_engine.data.adapters_openfootball import convert_rows
from omegaplus_engine.data.adapters_wfd import WorldFootballDatabaseCsvAdapter
from omegaplus_engine.data.schema_v2 import CanonicalMatchV2, from_wfd_record
from omegaplus_engine.data.source_registry import DataSource


def openfootball_batch_adapter(
    *,
    jsonl_path: str | Path,
    manifest_path: str | Path,
    competition_map_path: str | Path,
    retrieved_at_utc: datetime,
    upstream_licence: str,
) -> Callable[[DataSource], list[CanonicalMatchV2]]:
    """Create an adapter for a previously acquired, pinned OpenFootball batch."""
    jsonl = Path(jsonl_path)
    manifest_file = Path(manifest_path)
    competition_map_file = Path(competition_map_path)

    def adapt(source: DataSource) -> list[CanonicalMatchV2]:
        if source.source_id != "openfootball_world":
            raise ValueError("OpenFootball adapter requires source_id 'openfootball_world'")
        manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
        mapping = json.loads(competition_map_file.read_text(encoding="utf-8"))
        rows = [
            json.loads(line)
            for line in jsonl.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        if manifest.get("source_id") != source.source_id and manifest.get("repository") != source.source_id:
            raise ValueError("OpenFootball acquisition manifest source identity mismatch")
        return convert_rows(
            rows,
            competition_metadata=mapping,
            commit=str(manifest.get("commit") or ""),
            retrieved_at_utc=retrieved_at_utc,
            upstream_licence=upstream_licence,
        )

    return adapt


def world_football_database_adapter(
    *,
    csv_path: str | Path,
    expected_sha256: str,
    retrieved_at_utc: datetime,
) -> Callable[[DataSource], list[CanonicalMatchV2]]:
    """Create an adapter for a checksum-pinned World Football Database CSV."""
    reader = WorldFootballDatabaseCsvAdapter(csv_path, expected_sha256=expected_sha256)

    def adapt(source: DataSource) -> list[CanonicalMatchV2]:
        if source.source_id != "world_football_database_v1":
            raise ValueError("WFD adapter requires source_id 'world_football_database_v1'")
        if retrieved_at_utc.tzinfo is None or retrieved_at_utc.utcoffset() is None:
            raise ValueError("retrieved_at_utc must be timezone-aware")
        return [
            from_wfd_record(row, retrieved_at_utc=retrieved_at_utc)
            for row in reader.fetch_matches()
        ]

    return adapt
