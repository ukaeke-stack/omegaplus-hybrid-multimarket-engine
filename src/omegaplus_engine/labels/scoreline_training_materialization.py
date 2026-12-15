"""Split-preserving materialization of governed Dixon-Coles scoreline examples.

This joins separately approved full-time score labels to point-in-time feature
rows. It is a research dataset contract only: it does not authorize fitting,
evaluation, forecasting, or production use.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import re

from omegaplus_engine.data.schema_v2 import CanonicalMatchV2

_SPLITS = ("train", "validation", "test")
_SHA256 = re.compile(r"[0-9a-f]{64}")


def _timestamp(value: object, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be an ISO-8601 timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field} must be a valid ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must include a timezone")
    return parsed.astimezone(timezone.utc)


def _fingerprint(payload: Mapping[str, object]) -> str:
    encoded = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def materialize_dixon_coles_scoreline_dataset(
    records: Sequence[CanonicalMatchV2],
    *,
    partitioned_features: Mapping[str, object],
    scoreline_label_artifact: Mapping[str, object],
) -> dict[str, object]:
    """Join validated scoreline labels and PIT features one-to-one by split."""
    if not isinstance(records, Sequence) or isinstance(records, (str, bytes)) or not records:
        raise ValueError("records must be a non-empty sequence of canonical matches")
    if any(not isinstance(row, CanonicalMatchV2) for row in records):
        raise ValueError("records must contain only CanonicalMatchV2 rows")
    by_id = {row.match_id: row for row in records}
    if len(by_id) != len(records):
        raise ValueError("records contain duplicate match IDs")

    if not isinstance(partitioned_features, Mapping):
        raise ValueError("partitioned_features must be a mapping")
    if partitioned_features.get("assembly_schema") != "omegaplus-partitioned-point-in-time-features-v1":
        raise ValueError("unsupported point-in-time feature schema")
    if not isinstance(scoreline_label_artifact, Mapping):
        raise ValueError("scoreline_label_artifact must be a mapping")
    if scoreline_label_artifact.get("label_schema") != "omegaplus-dixon-coles-scoreline-labels-v1":
        raise ValueError("unsupported scoreline label schema")
    if scoreline_label_artifact.get("model_target") != "dixon_coles_full_time_scoreline":
        raise ValueError("unsupported scoreline model target")
    if scoreline_label_artifact.get("market_scope") != "over_2_5":
        raise ValueError("scoreline research data must remain scoped to Over 2.5")

    fingerprints = {}
    for name, source, field in (
        ("feature_assembly_fingerprint", partitioned_features, "assembly_fingerprint"),
        ("partition_fingerprint", partitioned_features, "partition_fingerprint"),
        ("eligibility_dataset_fingerprint", partitioned_features, "eligibility_dataset_fingerprint"),
        ("label_fingerprint", scoreline_label_artifact, "label_fingerprint"),
    ):
        value = source.get(field)
        if not isinstance(value, str) or _SHA256.fullmatch(value) is None:
            raise ValueError(f"invalid {name}")
        fingerprints[name] = value
    for field in ("assembly_fingerprint", "partition_fingerprint", "eligibility_dataset_fingerprint"):
        if scoreline_label_artifact.get(field) != partitioned_features.get(field):
            raise ValueError(f"scoreline labels and features have different {field}")

    feature_splits = partitioned_features.get("splits")
    label_splits = scoreline_label_artifact.get("labels_by_split")
    if not isinstance(feature_splits, Mapping) or not isinstance(label_splits, Mapping):
        raise ValueError("features and labels must contain split mappings")
    counts = scoreline_label_artifact.get("counts")
    if not isinstance(counts, Mapping):
        raise ValueError("scoreline label counts must be a mapping")

    materialized: dict[str, list[dict[str, object]]] = {}
    scoreline_counts: dict[str, int] = {}
    over_2_5_counts: dict[str, int] = {}
    all_targets: set[str] = set()

    for split in _SPLITS:
        block = feature_splits.get(split)
        if not isinstance(block, Mapping):
            raise ValueError(f"{split} feature split must be a mapping")
        rows = block.get("feature_rows")
        target_count = block.get("target_count")
        labels = label_splits.get(split)
        if not isinstance(rows, list) or isinstance(target_count, bool) or target_count != len(rows):
            raise ValueError(f"{split} feature rows/count are inconsistent")
        label_count = counts.get(split)
        if (not isinstance(labels, Mapping) or isinstance(label_count, bool)
                or not isinstance(label_count, int) or label_count != len(labels)):
            raise ValueError(f"{split} scoreline labels/count are inconsistent")

        feature_by_id: dict[str, Mapping[str, object]] = {}
        for feature in rows:
            if not isinstance(feature, Mapping):
                raise ValueError(f"{split} contains a malformed feature row")
            mid = feature.get("target_match_id")
            if not isinstance(mid, str) or mid not in by_id or mid in feature_by_id:
                raise ValueError(f"{split} contains an unknown or duplicate feature target")
            if mid in all_targets:
                raise ValueError(f"target {mid} occurs in more than one split")
            feature_by_id[mid] = feature
            all_targets.add(mid)

        if set(feature_by_id) != set(labels):
            raise ValueError(f"{split} feature and scoreline-label targets are not a complete one-to-one set")

        examples = []
        over_count = 0
        for mid in sorted(feature_by_id, key=lambda item: (
            _timestamp(feature_by_id[item].get("target_kickoff_utc"), f"{split}[{item}].target_kickoff_utc"),
            item,
        )):
            feature = feature_by_id[mid]
            label = labels[mid]
            record = by_id[mid]
            if not isinstance(label, Mapping) or label.get("target_match_id") != mid:
                raise ValueError(f"{split} label key and target ID differ for {mid}")
            if label.get("result_status") != "final" or label.get("label_schema") != "dixon-coles-scoreline-label-v1":
                raise ValueError(f"{split} label for {mid} is not a governed final scoreline label")
            if record.date_precision != "timestamp" or record.kickoff_utc is None:
                raise ValueError(f"canonical target {mid} has no verified kickoff")
            kickoff = record.kickoff_utc.astimezone(timezone.utc)
            if _timestamp(feature.get("target_kickoff_utc"), f"feature kickoff[{mid}]") != kickoff:
                raise ValueError(f"feature kickoff does not match canonical target {mid}")
            if _timestamp(label.get("kickoff_utc"), f"label kickoff[{mid}]") != kickoff:
                raise ValueError(f"label kickoff does not match canonical target {mid}")

            home_goals, away_goals = label.get("home_goals"), label.get("away_goals")
            if any(isinstance(value, bool) or not isinstance(value, int) or value < 0
                   for value in (home_goals, away_goals)):
                raise ValueError(f"scoreline label for {mid} has invalid goal counts")
            if (home_goals, away_goals) != (record.home_goals, record.away_goals):
                raise ValueError(f"scoreline label for {mid} conflicts with canonical final score")
            expected_over = home_goals + away_goals >= 3
            if label.get("over_2_5") is not expected_over:
                raise ValueError(f"scoreline label for {mid} has an inconsistent Over 2.5 derivation")

            available = _timestamp(label.get("available_at_utc"), f"label availability[{mid}]")
            if available < kickoff:
                raise ValueError(f"scoreline label for {mid} was available before kickoff")
            label_cutoff = _timestamp(scoreline_label_artifact.get("label_cutoff_utc"), "label_cutoff_utc")
            if available >= label_cutoff:
                raise ValueError(f"scoreline label for {mid} was not available by the upstream label cutoff")
            if (label.get("label_source_id") != record.upstream_source
                    or label.get("label_source_url") != record.upstream_source_url
                    or label.get("label_licence_reference") != record.upstream_licence):
                raise ValueError(f"scoreline label provenance for {mid} conflicts with canonical source provenance")
            evidence = label.get("availability_evidence_ref")
            if not isinstance(evidence, str) or not evidence.strip():
                raise ValueError(f"scoreline label for {mid} lacks availability evidence")
            features = feature.get("features")
            provenance = feature.get("provenance")
            if not isinstance(features, Mapping) or not isinstance(provenance, Mapping):
                raise ValueError(f"feature row for {mid} lacks features or provenance")
            if feature.get("competition_id") != record.competition_id:
                raise ValueError(f"feature competition for {mid} conflicts with canonical record")
            for field in ("home_team_id", "away_team_id", "feature_version"):
                value = feature.get(field)
                if not isinstance(value, str) or not value.strip():
                    raise ValueError(f"feature row for {mid} has invalid {field}")
            source_match_count = feature.get("source_match_count")
            if (isinstance(source_match_count, bool) or not isinstance(source_match_count, int)
                    or source_match_count < 0):
                raise ValueError(f"feature row for {mid} has invalid source_match_count")

            over_count += int(expected_over)
            examples.append({
                "target_match_id": mid,
                "target_kickoff_utc": kickoff.isoformat().replace("+00:00", "Z"),
                "competition_id": feature["competition_id"],
                "home_team_id": feature["home_team_id"],
                "away_team_id": feature["away_team_id"],
                "feature_version": feature["feature_version"],
                "features": deepcopy(dict(features)),
                "feature_provenance": deepcopy(dict(provenance)),
                "source_match_count": feature["source_match_count"],
                "target": {"home_goals": home_goals, "away_goals": away_goals},
                "label_provenance": {
                    "available_at_utc": available.isoformat().replace("+00:00", "Z"),
                    "availability_evidence_ref": evidence,
                    "source_id": label.get("label_source_id"),
                    "source_url": label.get("label_source_url"),
                    "licence_reference": label.get("label_licence_reference"),
                },
            })
        materialized[split] = examples
        scoreline_counts[split] = len(examples)
        over_2_5_counts[split] = over_count

    payload = {
        "dataset_schema": "omegaplus-dixon-coles-scoreline-training-dataset-v1",
        "model_target": "dixon_coles_full_time_scoreline",
        "market_scope": "over_2_5",
        **fingerprints,
        "splits": materialized,
        "scoreline_counts": scoreline_counts,
        "over_2_5_counts": over_2_5_counts,
    }
    return {
        **payload,
        "dataset_fingerprint": _fingerprint(payload),
        "example_counts": scoreline_counts,
        "splits": materialized,
        "scoreline_targets_materialized": True,
        "split_membership_preserved": True,
        "point_in_time_features_preserved": True,
        "model_training_authorized": False,
        "model_evaluation_authorized": False,
        "forecasting_authorized": False,
        "additional_market_enabled": False,
        "production_ready": False,
        "limitations": [
            "The artifact joins only separately governed final scoreline labels to point-in-time features.",
            "The derived Over 2.5 indicator is descriptive and does not activate another market.",
            "Feature and label source rights remain dependent on upstream approvals and evidence.",
            "No imputation, scaling, model fitting, evaluation, forecasting, or deployment is performed.",
        ],
    }
