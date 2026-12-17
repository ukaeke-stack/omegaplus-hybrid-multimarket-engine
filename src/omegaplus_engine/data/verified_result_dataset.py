"""Manifest verified result consensuses as an auditable dataset input.

This is an evidence/provenance boundary, not a source authenticator or a
licence/chronology eligibility decision. Each result must first be produced by
the fail-closed result reconciliation API.
"""
from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable

from omegaplus_engine.data.manifest import canonical_records_sha256
from omegaplus_engine.data.results_verification import VerifiedResultConsensus

_FINGERPRINT = re.compile(r"^sha256:[0-9a-f]{64}$")


def build_verified_result_dataset_manifest(
    consensuses: Iterable[VerifiedResultConsensus],
    *,
    dataset_version: str,
) -> dict:
    """Build a deterministic manifest from unique, independently reconciled results."""
    if not isinstance(dataset_version, str) or not dataset_version.strip():
        raise ValueError("dataset_version must be a non-empty string")
    rows = tuple(consensuses)
    if not rows:
        raise ValueError("at least one verified result consensus is required")

    seen_match_ids: set[str] = set()
    evidence = []
    records = []
    for index, item in enumerate(rows):
        if not isinstance(item, VerifiedResultConsensus):
            raise ValueError(f"consensuses[{index}] must be a VerifiedResultConsensus")
        record = item.match_record
        if not isinstance(record.match_id, str) or not record.match_id.strip():
            raise ValueError(f"consensuses[{index}] has an invalid match_id")
        match_id = record.match_id.strip()
        if match_id in seen_match_ids:
            raise ValueError(f"duplicate consensus fixture: {match_id}")
        seen_match_ids.add(match_id)

        if not isinstance(item.consensus_fingerprint, str) or not _FINGERPRINT.fullmatch(
            item.consensus_fingerprint
        ):
            raise ValueError(f"consensuses[{index}] has an invalid consensus fingerprint")
        if not isinstance(item.policy_version, str) or not item.policy_version.strip():
            raise ValueError(f"consensuses[{index}] has an invalid policy version")

        source_ids = tuple(item.source_ids)
        if (
            len(source_ids) < 2
            or any(not isinstance(source, str) or not source.strip() for source in source_ids)
            or len(set(source_ids)) != len(source_ids)
            or tuple(sorted(source_ids)) != source_ids
        ):
            raise ValueError(f"consensuses[{index}] source IDs must be unique, sorted, and include at least two sources")

        groups = tuple(item.source_independence_groups)
        if (
            len(groups) != len(source_ids)
            or tuple(source for source, _ in groups) != source_ids
            or any(not isinstance(group, str) or not group.strip() for _, group in groups)
            or len({group for _, group in groups}) < 2
        ):
            raise ValueError(f"consensuses[{index}] publisher groups do not prove two distinct configured groups")

        if record.source != f"consensus:{item.consensus_fingerprint}":
            raise ValueError(f"consensuses[{index}] canonical record is not bound to its consensus fingerprint")

        records.append(record)
        evidence.append({
            "match_id": match_id,
            "consensus_fingerprint": item.consensus_fingerprint,
            "policy_version": item.policy_version.strip(),
            "source_ids": list(source_ids),
            "source_independence_groups": [
                {"source_id": source, "publisher_group": group}
                for source, group in groups
            ],
        })

    evidence.sort(key=lambda row: row["match_id"])
    records.sort(key=lambda row: row.match_id)
    payload = {
        "manifest_version": 1,
        "dataset_version": dataset_version.strip(),
        "schema_version": "canonical-match-v1",
        "row_count": len(records),
        "canonical_records_sha256": canonical_records_sha256(records),
        "result_consensus_evidence": evidence,
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    return {**payload, "dataset_fingerprint": "sha256:" + hashlib.sha256(encoded.encode("utf-8")).hexdigest()}


def verify_verified_result_dataset_manifest(
    manifest: dict,
    consensuses: Iterable[VerifiedResultConsensus],
    *,
    dataset_version: str,
) -> None:
    """Rebuild and compare the complete manifest; reject any altered evidence."""
    expected = build_verified_result_dataset_manifest(
        consensuses, dataset_version=dataset_version
    )
    if not isinstance(manifest, dict) or manifest != expected:
        raise ValueError("verified result dataset manifest does not match consensus evidence")
