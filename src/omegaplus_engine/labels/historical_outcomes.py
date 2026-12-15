"""Generate separately governed historical outcomes without mutating feature rows."""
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


def _iso(value: datetime) -> str:
    return _utc(value, "timestamp").isoformat().replace("+00:00", "Z")


def _fingerprint(payload: Mapping[str, object]) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def build_separate_historical_outcome_labels(
    records: Sequence[CanonicalMatchV2],
    *,
    partitioned_features: Mapping[str, object],
    market_id: str,
    label_cutoff: datetime,
    label_approved_match_ids: set[str] | frozenset[str],
    final_result_confirmed_match_ids: set[str] | frozenset[str],
    label_available_at_by_match_id: Mapping[str, datetime],
    label_availability_evidence_by_match_id: Mapping[str, str],
) -> dict[str, object]:
    """Create outcome labels in a separate artifact keyed by target match ID.

    Label-purpose approval and result-availability evidence are independent
    inputs; feature-history approval is not reused. Labels are never inserted
    into the feature rows or their fingerprints.
    """
    market = get_market(market_id)
    if market.status != "research":
        raise ValueError(f"market {market_id} is not enabled for research labels")
    if market_id != "over_2_5" or market.outcomes != ("over", "under") or market.probability_kind != "binary":
        raise ValueError(f"market {market_id} has no implemented historical label contract")

    cutoff = _utc(label_cutoff, "label_cutoff")
    if not isinstance(records, Sequence) or isinstance(records, (str, bytes)):
        raise ValueError("records must be a sequence of CanonicalMatchV2 rows")
    rows = list(records)
    if any(not isinstance(row, CanonicalMatchV2) for row in rows):
        raise ValueError("records must contain only CanonicalMatchV2 rows")
    by_id = {row.match_id: row for row in rows}
    if len(by_id) != len(rows):
        raise ValueError("records contain duplicate match_id values")
    if not isinstance(label_approved_match_ids, (set, frozenset)):
        raise ValueError("label_approved_match_ids must be an explicit set")
    if any(not isinstance(mid, str) or not mid.strip() for mid in label_approved_match_ids):
        raise ValueError("label approval IDs must be non-empty strings")
    if not isinstance(final_result_confirmed_match_ids, (set, frozenset)):
        raise ValueError("final_result_confirmed_match_ids must be an explicit set")
    if any(not isinstance(mid, str) or not mid.strip() for mid in final_result_confirmed_match_ids):
        raise ValueError("final-result confirmation IDs must be non-empty strings")
    if not isinstance(label_available_at_by_match_id, Mapping):
        raise ValueError("label_available_at_by_match_id must be a mapping")
    if not isinstance(label_availability_evidence_by_match_id, Mapping):
        raise ValueError("label_availability_evidence_by_match_id must be a mapping")

    if not isinstance(partitioned_features, Mapping):
        raise ValueError("partitioned_features must be a mapping")
    if partitioned_features.get("assembly_schema") != "omegaplus-partitioned-point-in-time-features-v1":
        raise ValueError("unsupported partitioned feature assembly schema")
    feature_fingerprint = partitioned_features.get("assembly_fingerprint")
    partition_fingerprint = partitioned_features.get("partition_fingerprint")
    eligibility_fingerprint = partitioned_features.get("eligibility_dataset_fingerprint")
    for name, value in (
        ("assembly_fingerprint", feature_fingerprint),
        ("partition_fingerprint", partition_fingerprint),
        ("eligibility_dataset_fingerprint", eligibility_fingerprint),
    ):
        if not isinstance(value, str) or _HEX_SHA256.fullmatch(value) is None:
            raise ValueError(f"partitioned feature assembly has invalid {name}")
    split_data = partitioned_features.get("splits")
    if not isinstance(split_data, Mapping) or set(split_data) != set(_SPLITS):
        raise ValueError("partitioned feature assembly must contain train, validation, and test splits")

    labels_by_split: dict[str, dict[str, object]] = {}
    exclusions_by_split: dict[str, list[dict[str, str]]] = {}
    seen_targets: set[str] = set()
    for split in _SPLITS:
        block = split_data[split]
        if not isinstance(block, Mapping):
            raise ValueError(f"{split} feature block must be a mapping")
        feature_rows = block.get("feature_rows")
        count = block.get("target_count")
        if not isinstance(feature_rows, list) or not isinstance(count, int) or isinstance(count, bool) or count != len(feature_rows):
            raise ValueError(f"{split} feature rows/count are inconsistent")
        labels: dict[str, object] = {}
        exclusions: list[dict[str, str]] = []
        for feature_row in feature_rows:
            if not isinstance(feature_row, Mapping):
                raise ValueError(f"{split} contains a malformed feature row")
            target_id = feature_row.get("target_match_id")
            if not isinstance(target_id, str) or target_id not in by_id:
                raise ValueError(f"{split} contains an unknown target match ID")
            if target_id in seen_targets:
                raise ValueError(f"target {target_id} occurs in more than one split")
            seen_targets.add(target_id)
            target = by_id[target_id]
            if target.date_precision != "timestamp" or target.kickoff_utc is None:
                exclusions.append({"match_id": target_id, "reason": "target_kickoff_timestamp_missing"})
                continue
            kickoff = _utc(target.kickoff_utc, f"target kickoff[{target_id}]")
            if target_id not in label_approved_match_ids:
                exclusions.append({"match_id": target_id, "reason": "label_purpose_rights_not_approved"})
                continue
            if target_id not in final_result_confirmed_match_ids:
                exclusions.append({"match_id": target_id, "reason": "final_result_not_confirmed"})
                continue
            available_value = label_available_at_by_match_id.get(target_id)
            evidence = label_availability_evidence_by_match_id.get(target_id)
            if available_value is None or not isinstance(evidence, str) or not evidence.strip():
                exclusions.append({"match_id": target_id, "reason": "label_availability_evidence_missing"})
                continue
            available = _utc(available_value, f"label_available_at[{target_id}]")
            if available < kickoff:
                exclusions.append({"match_id": target_id, "reason": "label_available_before_kickoff"})
                continue
            if available >= cutoff:
                exclusions.append({"match_id": target_id, "reason": "label_not_available_by_cutoff"})
                continue
            labels[target_id] = {
                "target_match_id": target_id,
                "market_id": market.market_id,
                "label_schema": "historical-outcome-label-v1",
                "result_status": "final",
                "outcome": "over" if target.home_goals + target.away_goals >= 3 else "under",
                "available_at_utc": _iso(available),
                "availability_evidence_ref": evidence,
                "label_source_id": target.upstream_source,
                "label_source_url": target.upstream_source_url,
                "label_licence_reference": target.upstream_licence,
            }
        labels_by_split[split] = labels
        exclusions_by_split[split] = sorted(exclusions, key=lambda item: item["match_id"])

    payload = {
        "label_schema": "omegaplus-separate-historical-labels-v1",
        "market_id": market_id,
        "label_cutoff_utc": _iso(cutoff),
        "feature_assembly_fingerprint": feature_fingerprint,
        "partition_fingerprint": partition_fingerprint,
        "eligibility_dataset_fingerprint": eligibility_fingerprint,
        "labels_by_split": labels_by_split,
        "exclusions_by_split": exclusions_by_split,
    }
    return {
        "label_schema": "omegaplus-separate-historical-labels-v1",
        "label_fingerprint": _fingerprint(payload),
        "market_id": market_id,
        "label_cutoff_utc": _iso(cutoff),
        "feature_assembly_fingerprint": feature_fingerprint,
        "partition_fingerprint": partition_fingerprint,
        "eligibility_dataset_fingerprint": eligibility_fingerprint,
        "counts": {split: len(labels_by_split[split]) for split in _SPLITS},
        "labels_by_split": labels_by_split,
        "exclusions_by_split": exclusions_by_split,
        "labels_embedded_in_features": False,
        "training_examples_built": False,
        "model_training_authorized": False,
        "production_ready": False,
        "limitations": [
            "Only the research-enabled Over 2.5 label contract is implemented.",
            "Label-purpose rights approval is supplied separately from feature-history approval.",
            "Each label requires an explicit final-result confirmation and availability evidence at or after kickoff and strictly before label_cutoff.",
            "Labels are a separate artifact and are not joined to or embedded in feature rows.",
            "This does not build training examples, fit models, generate forecasts, or authorize production.",
        ],
    }
