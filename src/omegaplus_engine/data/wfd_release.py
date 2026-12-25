"""Release-level provenance and conservative row-licence audit for WFD imports."""
from __future__ import annotations

import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from omegaplus_engine.data.manifest import sha256_file
from omegaplus_engine.data.schema_v2 import canonical_v2_sha256

WFD_DATASET_VERSION = "1.0.0"
WFD_DOI = "10.5281/zenodo.24420784"
WFD_DATASET_URL = "https://huggingface.co/datasets/mattcrawford/world-football-match-results"
WFD_DECLARED_RELEASE_LICENCE = "CC BY 4.0"


def _normalise_licence(value: str) -> str:
    return " ".join(value.strip().casefold().replace("_", " ").split())


def audit_wfd_row_licences(records, *, approved_training_licences=()) -> dict:
    """Count row-level terms; unknown or unapproved terms remain review-only.

    The allowlist is an explicit operator decision, not a legal conclusion. The
    empty default deliberately approves no row for model-training use.
    """
    approved = {_normalise_licence(value) for value in approved_training_licences}
    counts = Counter(record.upstream_licence.strip() for record in records)
    eligible = [
        record for record in records
        if _normalise_licence(record.upstream_licence) in approved
    ]
    review = len(records) - len(eligible)
    missing_attribution = [
        record.match_id for record in records
        if not record.upstream_source.strip()
        or not record.upstream_source_url.strip()
        or urlparse(record.upstream_source_url).scheme != "https"
    ]
    return {
        "row_count": len(records),
        "licence_counts": dict(sorted(counts.items(), key=lambda item: item[0].casefold())),
        "approved_training_licences": sorted(approved),
        "training_eligible_row_count": len(eligible),
        "training_review_required_row_count": review,
        "attribution_complete_row_count": len(records) - len(missing_attribution),
        "attribution_incomplete_match_ids": missing_attribution,
        "policy_note": (
            "Eligibility is based only on the caller-supplied exact licence allowlist; "
            "this audit is not legal advice and does not override upstream terms."
        ),
    }


def build_wfd_release_manifest(
    source_path: str | Path,
    records,
    *,
    retrieved_at_utc: datetime,
    approved_training_licences=(),
) -> dict:
    """Build a release manifest after the adapter has verified the source checksum."""
    if not records:
        raise ValueError("cannot build a WFD release manifest for zero records")
    if retrieved_at_utc.tzinfo is None or retrieved_at_utc.utcoffset() is None:
        raise ValueError("retrieved_at_utc must be timezone-aware")
    retrieved = retrieved_at_utc.astimezone(timezone.utc)
    return {
        "manifest_version": 1,
        "schema_version": "canonical-match-v2",
        "dataset": "World Football Database historical match results",
        "dataset_version": WFD_DATASET_VERSION,
        "doi": WFD_DOI,
        "dataset_url": WFD_DATASET_URL,
        "declared_release_licence": WFD_DECLARED_RELEASE_LICENCE,
        "source_file": Path(source_path).name,
        "source_sha256": sha256_file(source_path),
        "canonical_records_sha256": canonical_v2_sha256(records),
        "retrieved_at_utc": retrieved.isoformat().replace("+00:00", "Z"),
        "row_count": len(records),
        "date_precision_counts": {
            key: sum(record.date_precision == key for record in records)
            for key in ("date", "timestamp")
        },
        "row_licence_audit": audit_wfd_row_licences(
            records, approved_training_licences=approved_training_licences
        ),
        "attribution_requirement": (
            "Retain row-level upstream_source, upstream_source_url and "
            "upstream_licence; review source-specific terms before reuse."
        ),
    }


def write_wfd_release_manifest(manifest: dict, path: str | Path) -> Path:
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + chr(10),
        encoding="utf-8",
    )
    return destination
