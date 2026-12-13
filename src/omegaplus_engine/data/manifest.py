"""Reproducible provenance manifests for imported match datasets."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.quality import audit_dataset

SCHEMA_VERSION = "canonical-match-v1"


def sha256_file(path: str | Path) -> str:
    """Return the SHA-256 digest of a source file without loading it all into memory."""
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def build_import_manifest(
    source_path: str | Path,
    records: list[MatchRecord],
    *,
    source_id: str,
    ingested_at_utc: datetime | None = None,
) -> dict:
    """Build provenance metadata; caller supplies the registered provider ID.

    The manifest deliberately records no credentials and does not imply that a
    provider is licensed or approved for a particular use.
    """
    if not source_id or not source_id.strip():
        raise ValueError("source_id must be a non-empty registered source identifier")
    ingested = ingested_at_utc or datetime.now(timezone.utc)
    if ingested.tzinfo is None or ingested.utcoffset() is None:
        raise ValueError("ingested_at_utc must include a timezone")
    ingested = ingested.astimezone(timezone.utc)
    report = audit_dataset(records)
    return {
        "manifest_version": 1,
        "schema_version": SCHEMA_VERSION,
        "source_id": source_id.strip(),
        "source_file": Path(source_path).name,
        "source_sha256": sha256_file(source_path),
        "ingested_at_utc": ingested.isoformat().replace("+00:00", "Z"),
        "row_count": report.row_count,
        "unique_match_ids": report.unique_match_ids,
        "earliest_kickoff_utc": (
            report.earliest_kickoff.isoformat().replace("+00:00", "Z")
            if report.earliest_kickoff else None
        ),
        "latest_kickoff_utc": (
            report.latest_kickoff.isoformat().replace("+00:00", "Z")
            if report.latest_kickoff else None
        ),
        "quality": {
            "duplicate_fixture_groups": report.duplicate_fixture_groups,
            "conflicting_fixture_groups": report.conflicting_fixture_groups,
            "competition_count": report.competition_count,
            "team_count": report.team_count,
            "source_counts": report.source_counts,
            "competition_counts": report.competition_counts,
            "over_2_5_count": report.over_2_5_count,
            "over_2_5_rate": report.over_2_5_rate,
        },
    }


def write_import_manifest(manifest: dict, path: str | Path) -> Path:
    """Write a stable, human-readable JSON manifest."""
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + chr(10),
        encoding="utf-8",
    )
    return destination
