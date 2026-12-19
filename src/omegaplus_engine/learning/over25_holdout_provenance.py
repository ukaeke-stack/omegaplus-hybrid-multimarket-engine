"""Holdout provenance and feature-timing audit for Over 2.5 evaluation data.

The audit checks supplied manifest consistency and timestamp-based leakage
conditions. Hashes and caller-supplied identifiers do not authenticate external
sources or prove that a holdout was kept private before evaluation.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
import hashlib
import json

_SCHEMA = "omegaplus-over25-holdout-provenance-audit-v1"
_SPLITS = {"train", "validation", "holdout"}
_ARTIFACT_FIELDS = {
    "model_version", "benchmark_version", "feature_schema_version",
    "scoring_code_version", "evaluation_plan_version",
}


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False)


def _timestamp(value: object, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a timezone-aware ISO-8601 timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field} must be a valid ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must include a timezone")
    return parsed


def _required_text(value: object, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty string")
    return value.strip()


def audit_over25_holdout_provenance(
    records: Sequence[Mapping],
    *,
    dataset_id: str,
    collection_cutoff_at: str,
    frozen_artifacts: Mapping[str, str],
) -> dict[str, object]:
    """Audit split separation, fixture identity and pre-match feature timing.

    Each record contains one fixture and a list of features with availability
    timestamps. Feature values are deliberately not required or fingerprinted.
    """
    dataset_id = _required_text(dataset_id, "dataset_id")
    cutoff = _timestamp(collection_cutoff_at, "collection_cutoff_at")
    if not isinstance(frozen_artifacts, Mapping) or set(frozen_artifacts) != _ARTIFACT_FIELDS:
        raise ValueError("frozen_artifacts must contain the exact required artifact versions")
    artifacts = {
        key: _required_text(value, f"frozen_artifacts.{key}")
        for key, value in frozen_artifacts.items()
    }
    if not isinstance(records, Sequence) or isinstance(records, (str, bytes)) or not records:
        raise ValueError("records must be a non-empty sequence")

    expected = {
        "dataset_id", "fixture_id", "split", "kickoff_at", "prediction_at",
        "settlement_at", "settlement_source", "source_record_id", "features",
    }
    seen_fixtures: dict[str, str] = {}
    split_kickoffs: dict[str, list[datetime]] = {split: [] for split in _SPLITS}
    split_counts = {split: 0 for split in sorted(_SPLITS)}
    findings: list[dict[str, str]] = []
    normalized = []

    for index, raw in enumerate(records):
        if not isinstance(raw, Mapping) or set(raw) != expected:
            raise ValueError(f"records[{index}] does not match the exact provenance schema")
        if _required_text(raw["dataset_id"], f"records[{index}].dataset_id") != dataset_id:
            raise ValueError(f"records[{index}] dataset_id does not match manifest")
        fixture_id = _required_text(raw["fixture_id"], f"records[{index}].fixture_id")
        split = _required_text(raw["split"], f"records[{index}].split")
        if split not in _SPLITS:
            raise ValueError(f"records[{index}].split must be train, validation or holdout")
        if fixture_id in seen_fixtures:
            prior = seen_fixtures[fixture_id]
            reason = "cross_split_fixture_overlap" if prior != split else "duplicate_fixture_record"
            findings.append({"code": reason, "fixture_id": fixture_id,
                             "detail": f"fixture appears in {prior} and {split}"})
        else:
            seen_fixtures[fixture_id] = split
        split_counts[split] += 1

        kickoff = _timestamp(raw["kickoff_at"], f"records[{index}].kickoff_at")
        prediction = _timestamp(raw["prediction_at"], f"records[{index}].prediction_at")
        settlement = _timestamp(raw["settlement_at"], f"records[{index}].settlement_at")
        split_kickoffs[split].append(kickoff)
        if prediction >= kickoff:
            findings.append({"code": "prediction_not_pre_match", "fixture_id": fixture_id,
                             "detail": "prediction timestamp must precede kickoff"})
        if settlement < kickoff:
            findings.append({"code": "settlement_precedes_kickoff", "fixture_id": fixture_id,
                             "detail": "settlement timestamp precedes kickoff"})
        if cutoff > prediction:
            findings.append({"code": "collection_cutoff_after_prediction",
                             "fixture_id": fixture_id,
                             "detail": "dataset collection cutoff is later than prediction"})
        settlement_source = _required_text(
            raw["settlement_source"], f"records[{index}].settlement_source")
        source_record_id = _required_text(
            raw["source_record_id"], f"records[{index}].source_record_id")

        features = raw["features"]
        if not isinstance(features, Sequence) or isinstance(features, (str, bytes)) or not features:
            raise ValueError(f"records[{index}].features must be a non-empty sequence")
        feature_names = set()
        normalized_features = []
        for feature_index, feature in enumerate(features):
            if not isinstance(feature, Mapping) or set(feature) != {"name", "available_at"}:
                raise ValueError(
                    f"records[{index}].features[{feature_index}] has an invalid schema")
            name = _required_text(
                feature["name"], f"records[{index}].features[{feature_index}].name")
            if name in feature_names:
                raise ValueError(f"records[{index}] contains duplicate feature name: {name}")
            feature_names.add(name)
            available = _timestamp(
                feature["available_at"],
                f"records[{index}].features[{feature_index}].available_at")
            if available > prediction:
                findings.append({"code": "feature_available_after_prediction",
                                 "fixture_id": fixture_id,
                                 "detail": f"feature {name} became available after prediction"})
            if available > kickoff:
                findings.append({"code": "post_kickoff_feature",
                                 "fixture_id": fixture_id,
                                 "detail": f"feature {name} became available after kickoff"})
            normalized_features.append({
                "name": name, "available_at": available.isoformat()
            })

        normalized.append({
            "dataset_id": dataset_id, "fixture_id": fixture_id, "split": split,
            "kickoff_at": kickoff.isoformat(), "prediction_at": prediction.isoformat(),
            "settlement_at": settlement.isoformat(),
            "settlement_source": settlement_source,
            "source_record_id": source_record_id,
            "features": sorted(normalized_features, key=lambda item: item["name"]),
        })

    # A leakage-safe temporal holdout requires every split to occur strictly
    # after the preceding split; disjoint fixture IDs alone are insufficient.
    ordered_splits = ("train", "validation", "holdout")
    for earlier, later in zip(ordered_splits, ordered_splits[1:]):
        if split_kickoffs[earlier] and split_kickoffs[later]:
            if max(split_kickoffs[earlier]) >= min(split_kickoffs[later]):
                findings.append({
                    "code": "split_temporal_order_violation",
                    "fixture_id": "",
                    "detail": f"{earlier} kickoff range overlaps or follows {later}",
                })

    for required_split in sorted(_SPLITS):
        if split_counts[required_split] == 0:
            findings.append({"code": "missing_split", "fixture_id": "",
                             "detail": f"no {required_split} records supplied"})

    findings.sort(key=lambda item: (
        item["code"], item["fixture_id"], item["detail"]))
    report = {
        "report_schema": _SCHEMA,
        "market": "over_2_5_total_match_goals",
        "dataset_id": dataset_id,
        "collection_cutoff_at": cutoff.isoformat(),
        "frozen_artifacts": artifacts,
        "record_count": len(normalized),
        "split_counts": split_counts,
        "findings": findings,
        "structural_audit_passed": not findings,
        "feature_timing_checks_passed": not any(
            item["code"] in {
                "prediction_not_pre_match", "collection_cutoff_after_prediction",
                "feature_available_after_prediction", "post_kickoff_feature",
            } for item in findings),
        "split_separation_passed": not any(
            item["code"] in {"cross_split_fixture_overlap", "duplicate_fixture_record",
                             "missing_split", "split_temporal_order_violation"}
            for item in findings),
        "source_authenticity_verified": False,
        "settlement_authenticity_verified": False,
        "holdout_custody_verified": False,
        "artifact_immutability_verified": False,
        "status": "diagnostic_only",
        "forecasting_authorized": False,
        "production_authorized": False,
        "input_fingerprint": hashlib.sha256(_canonical({
            "schema": _SCHEMA, "dataset_id": dataset_id,
            "collection_cutoff_at": cutoff.isoformat(),
            "frozen_artifacts": artifacts, "records": normalized,
        }).encode("utf-8")).hexdigest(),
    }
    report["report_fingerprint"] = hashlib.sha256(
        _canonical(report).encode("utf-8")).hexdigest()
    return report
