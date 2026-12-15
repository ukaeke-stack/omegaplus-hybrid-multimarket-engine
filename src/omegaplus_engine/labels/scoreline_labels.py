"""Separately governed full-time score labels for Dixon-Coles research fitting.

Scoreline labels are a model-training target, not an additional enabled betting
market. The only research-enabled market remains Over 2.5.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
import hashlib
import json
import re

from omegaplus_engine.data.schema_v2 import CanonicalMatchV2
from omegaplus_engine.markets.catalog import get_market

_HEX_SHA256 = re.compile(r"[0-9a-f]{64}")
_SPLITS = ("train", "validation", "test")


def _utc(value: datetime, field: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc)


def _fingerprint(payload: Mapping[str, object]) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def build_dixon_coles_scoreline_labels(
    records: Sequence[CanonicalMatchV2],
    *,
    partitioned_features: Mapping[str, object],
    label_cutoff: datetime,
    scoreline_approved_match_ids: set[str] | frozenset[str],
    final_result_confirmed_match_ids: set[str] | frozenset[str],
    label_available_at_by_match_id: Mapping[str, datetime],
    label_availability_evidence_by_match_id: Mapping[str, str],
) -> dict[str, object]:
    """Create scoreline labels under explicit purpose-specific rights/evidence gates.

    Each target must appear in exactly one chronological feature partition.
    Scoreline approval is independent from feature-history and Over 2.5 label
    approval. Results must be final and available at/after kickoff but strictly
    before label_cutoff. The returned artifact is separate from feature rows.
    """
    market = get_market("over_2_5")
    if market.status != "research":
        raise ValueError("Over 2.5 must remain research-enabled for this model stage")
    cutoff = _utc(label_cutoff, "label_cutoff")
    if not isinstance(records, Sequence) or isinstance(records, (str, bytes)):
        raise ValueError("records must be a sequence of CanonicalMatchV2 rows")
    rows = list(records)
    if any(not isinstance(row, CanonicalMatchV2) for row in rows):
        raise ValueError("records must contain only CanonicalMatchV2 rows")
    by_id = {row.match_id: row for row in rows}
    if len(by_id) != len(rows):
        raise ValueError("records contain duplicate match_id values")
    if not isinstance(scoreline_approved_match_ids, (set, frozenset)):
        raise ValueError("scoreline_approved_match_ids must be an explicit set")
    if not isinstance(final_result_confirmed_match_ids, (set, frozenset)):
        raise ValueError("final_result_confirmed_match_ids must be an explicit set")
    for name, values in (("scoreline_approved_match_ids", scoreline_approved_match_ids),
                         ("final_result_confirmed_match_ids", final_result_confirmed_match_ids)):
        if any(not isinstance(mid, str) or not mid.strip() for mid in values):
            raise ValueError(f"{name} must contain non-empty match IDs")
    if not isinstance(label_available_at_by_match_id, Mapping):
        raise ValueError("label_available_at_by_match_id must be a mapping")
    if not isinstance(label_availability_evidence_by_match_id, Mapping):
        raise ValueError("label_availability_evidence_by_match_id must be a mapping")
    if not isinstance(partitioned_features, Mapping):
        raise ValueError("partitioned_features must be a mapping")
    if partitioned_features.get("assembly_schema") != "omegaplus-partitioned-point-in-time-features-v1":
        raise ValueError("unsupported partitioned feature assembly schema")

    fingerprints = {}
    for field in ("assembly_fingerprint", "partition_fingerprint", "eligibility_dataset_fingerprint"):
        value = partitioned_features.get(field)
        if not isinstance(value, str) or _HEX_SHA256.fullmatch(value) is None:
            raise ValueError(f"partitioned features have invalid {field}")
        fingerprints[field] = value
    split_data = partitioned_features.get("splits")
    if not isinstance(split_data, Mapping):
        raise ValueError("partitioned features must contain split mappings")

    labels_by_split: dict[str, dict[str, object]] = {}
    exclusions_by_split: dict[str, list[dict[str, str]]] = {}
    seen: set[str] = set()
    for split in _SPLITS:
        block = split_data.get(split)
        if not isinstance(block, Mapping):
            raise ValueError(f"{split} feature block must be a mapping")
        feature_rows = block.get("feature_rows")
        count = block.get("target_count")
        if not isinstance(feature_rows, list) or isinstance(count, bool) or not isinstance(count, int) or count != len(feature_rows):
            raise ValueError(f"{split} feature rows/count are inconsistent")
        labels: dict[str, object] = {}
        exclusions: list[dict[str, str]] = []
        for feature in feature_rows:
            if not isinstance(feature, Mapping):
                raise ValueError(f"{split} contains a malformed feature row")
            match_id = feature.get("target_match_id")
            if not isinstance(match_id, str) or match_id not in by_id:
                raise ValueError(f"{split} contains an unknown target match ID")
            if match_id in seen:
                raise ValueError(f"target {match_id} appears in multiple splits")
            seen.add(match_id)
            target = by_id[match_id]
            if target.date_precision != "timestamp" or target.kickoff_utc is None:
                exclusions.append({"match_id": match_id, "reason": "target_kickoff_timestamp_missing"})
                continue
            kickoff = _utc(target.kickoff_utc, f"kickoff[{match_id}]")
            if match_id not in scoreline_approved_match_ids:
                exclusions.append({"match_id": match_id, "reason": "scoreline_purpose_rights_not_approved"})
                continue
            if match_id not in final_result_confirmed_match_ids:
                exclusions.append({"match_id": match_id, "reason": "final_result_not_confirmed"})
                continue
            available_value = label_available_at_by_match_id.get(match_id)
            evidence = label_availability_evidence_by_match_id.get(match_id)
            if available_value is None or not isinstance(evidence, str) or not evidence.strip():
                exclusions.append({"match_id": match_id, "reason": "scoreline_availability_evidence_missing"})
                continue
            available = _utc(available_value, f"label_available_at[{match_id}]")
            if available < kickoff:
                exclusions.append({"match_id": match_id, "reason": "scoreline_available_before_kickoff"})
                continue
            if available >= cutoff:
                exclusions.append({"match_id": match_id, "reason": "scoreline_not_available_by_cutoff"})
                continue
            labels[match_id] = {
                "target_match_id": match_id,
                "model_target": "dixon_coles_full_time_scoreline",
                "market_scope": "over_2_5",
                "label_schema": "dixon-coles-scoreline-label-v1",
                "result_status": "final",
                "home_goals": target.home_goals,
                "away_goals": target.away_goals,
                "over_2_5": target.home_goals + target.away_goals >= 3,
                "kickoff_utc": kickoff.isoformat().replace("+00:00", "Z"),
                "available_at_utc": available.isoformat().replace("+00:00", "Z"),
                "availability_evidence_ref": evidence,
                "label_source_id": target.upstream_source,
                "label_source_url": target.upstream_source_url,
                "label_licence_reference": target.upstream_licence,
            }
        labels_by_split[split] = labels
        exclusions_by_split[split] = sorted(exclusions, key=lambda item: item["match_id"])

    payload = {
        "label_schema": "omegaplus-dixon-coles-scoreline-labels-v1",
        "model_target": "dixon_coles_full_time_scoreline",
        "market_scope": "over_2_5",
        "label_cutoff_utc": cutoff.isoformat().replace("+00:00", "Z"),
        **fingerprints,
        "labels_by_split": labels_by_split,
        "exclusions_by_split": exclusions_by_split,
    }
    return {
        "label_schema": "omegaplus-dixon-coles-scoreline-labels-v1",
        "label_fingerprint": _fingerprint(payload),
        "model_target": "dixon_coles_full_time_scoreline",
        "market_scope": "over_2_5",
        "label_cutoff_utc": payload["label_cutoff_utc"],
        **fingerprints,
        "counts": {split: len(labels_by_split[split]) for split in _SPLITS},
        "labels_by_split": labels_by_split,
        "exclusions_by_split": exclusions_by_split,
        "labels_embedded_in_features": False,
        "additional_market_enabled": False,
        "model_training_authorized": False,
        "production_ready": False,
        "limitations": [
            "Scoreline-purpose approval is separate from feature-history and binary Over 2.5 label approval.",
            "This artifact is a research data contract, not an authorization to train or evaluate.",
            "The only research-enabled betting market remains Over 2.5.",
            "Source rights and final-result confirmations are caller-supplied and not independently authenticated here.",
        ],
    }
