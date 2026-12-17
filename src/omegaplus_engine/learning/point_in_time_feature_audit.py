"""Point-in-time feature provenance and leakage audit.

Audits caller-supplied training and forecast feature snapshots against their
declared use times. It does not authenticate source timestamps or prove that
the caller's feature catalogue is complete.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
import hashlib
import json
import math


_SCHEMA = "omegaplus-point-in-time-feature-audit-v1"
_TRAIN_FIELDS = {"fixture_id", "feature_name", "value", "source_reference", "source_available_at_utc", "observed_at_utc"}
_FORECAST_FIELDS = _TRAIN_FIELDS | {"forecast_generated_at_utc"}


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def _timestamp(value, field):
    if not isinstance(value, str):
        raise ValueError(f"{field} must be an ISO-8601 timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field} must be an ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return parsed.astimezone(timezone.utc)


def _validate_value(value, field):
    if value is None or isinstance(value, (dict, list, bool)):
        raise ValueError(f"{field} must be a non-null numeric or string scalar")
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError(f"{field} must be finite")
    if not isinstance(value, (int, float, str)):
        raise ValueError(f"{field} must be a non-null numeric or string scalar")
    _canonical(value)


def _validate_feature_rows(rows, expected_fixtures, feature_names, *, training_cutoff=None):
    if not isinstance(rows, Sequence) or isinstance(rows, (str, bytes)):
        raise ValueError("feature rows must be a sequence")
    seen = set()
    normalized = []
    expected_pairs = {(fixture, feature) for fixture in expected_fixtures for feature in feature_names}
    for index, raw in enumerate(rows):
        if not isinstance(raw, Mapping):
            raise ValueError(f"feature row {index} must be a mapping")
        is_training = training_cutoff is not None
        expected_fields = _TRAIN_FIELDS if is_training else _FORECAST_FIELDS
        if set(raw) != expected_fields:
            raise ValueError(f"feature row {index} does not match exact schema")
        fixture_id = raw["fixture_id"]
        feature_name = raw["feature_name"]
        if not isinstance(fixture_id, str) or not fixture_id.strip() or not isinstance(feature_name, str) or not feature_name.strip():
            raise ValueError(f"feature row {index} has invalid fixture_id or feature_name")
        pair = (fixture_id, feature_name)
        if pair in seen:
            raise ValueError(f"duplicate feature snapshot: {fixture_id}/{feature_name}")
        seen.add(pair)
        if pair not in expected_pairs:
            raise ValueError(f"unexpected feature snapshot: {fixture_id}/{feature_name}")
        if not isinstance(raw["source_reference"], str) or not raw["source_reference"].strip():
            raise ValueError(f"feature row {index} requires source_reference")
        _validate_value(raw["value"], f"feature row {index}.value")
        available = _timestamp(raw["source_available_at_utc"], f"feature row {index}.source_available_at_utc")
        observed = _timestamp(raw["observed_at_utc"], f"feature row {index}.observed_at_utc")
        if is_training:
            if available > observed:
                raise ValueError(f"feature {fixture_id}/{feature_name} was observed before its source became available")
            if observed > training_cutoff:
                raise ValueError(f"training feature {fixture_id}/{feature_name} is after training cutoff")
            normalized_row = {
                "fixture_id": fixture_id, "feature_name": feature_name, "value": raw["value"],
                "source_reference": raw["source_reference"].strip(),
                "source_available_at_utc": available.isoformat().replace("+00:00", "Z"),
                "observed_at_utc": observed.isoformat().replace("+00:00", "Z"),
            }
        else:
            generated = _timestamp(raw["forecast_generated_at_utc"], f"feature row {index}.forecast_generated_at_utc")
            if available > generated:
                raise ValueError(f"feature {fixture_id}/{feature_name} was unavailable at forecast generation")
            if observed > generated:
                raise ValueError(f"feature {fixture_id}/{feature_name} was observed after forecast generation")
            if available > observed:
                raise ValueError(f"feature {fixture_id}/{feature_name} was observed before its source became available")
            normalized_row = {
                "fixture_id": fixture_id, "feature_name": feature_name, "value": raw["value"],
                "source_reference": raw["source_reference"].strip(),
                "source_available_at_utc": available.isoformat().replace("+00:00", "Z"),
                "observed_at_utc": observed.isoformat().replace("+00:00", "Z"),
                "forecast_generated_at_utc": generated.isoformat().replace("+00:00", "Z"),
            }
        normalized.append(normalized_row)
    missing = expected_pairs - seen
    if missing:
        raise ValueError(f"feature snapshot coverage is incomplete ({len(missing)} missing)")
    normalized.sort(key=lambda row: (row["fixture_id"], row["feature_name"]))
    return normalized


def audit_point_in_time_features(
    training_manifest: Mapping,
    holdout_manifest: Mapping,
    training_feature_rows: Sequence[Mapping],
    forecast_feature_rows: Sequence[Mapping],
    *,
    training_cutoff_utc: str,
    feature_catalogue: Sequence[str],
) -> dict:
    """Audit feature availability at training and forecast use times."""
    from .dataset_provenance import verify_dataset_manifest

    if not isinstance(training_manifest, Mapping) or not verify_dataset_manifest(training_manifest):
        raise ValueError("training dataset manifest is invalid")
    if not isinstance(holdout_manifest, Mapping) or not verify_dataset_manifest(holdout_manifest):
        raise ValueError("holdout dataset manifest is invalid")
    if training_manifest["metadata"]["dataset_role"] != "train":
        raise ValueError("training manifest must have dataset_role=train")
    if holdout_manifest["metadata"]["dataset_role"] != "holdout":
        raise ValueError("holdout manifest must have dataset_role=holdout")
    cutoff = _timestamp(training_cutoff_utc, "training_cutoff_utc")
    train_meta = training_manifest["metadata"]
    holdout_meta = holdout_manifest["metadata"]
    train_settlement = _timestamp(train_meta["settlement_cutoff_utc"], "training settlement cutoff")
    train_window_end = _timestamp(train_meta["window_end_utc"], "training window end")
    holdout_start = _timestamp(holdout_meta["window_start_utc"], "holdout window start")
    if train_settlement > cutoff or train_window_end > cutoff:
        raise ValueError("training manifest extends beyond training cutoff")
    if cutoff >= holdout_start:
        raise ValueError("training cutoff must precede holdout window")

    if not isinstance(feature_catalogue, Sequence) or isinstance(feature_catalogue, (str, bytes)) or not feature_catalogue:
        raise ValueError("feature_catalogue must be a non-empty sequence")
    if any(not isinstance(name, str) or not name.strip() for name in feature_catalogue):
        raise ValueError("feature_catalogue entries must be non-empty strings")
    features = [name.strip() for name in feature_catalogue]
    if len(set(features)) != len(features):
        raise ValueError("feature_catalogue contains duplicates")

    train_ids = {row["fixture_id"] for row in training_manifest["rows"]}
    holdout_ids = {row["fixture_id"] for row in holdout_manifest["rows"]}
    if train_ids.intersection(holdout_ids):
        raise ValueError("training and holdout fixture identifiers overlap")

    train_rows = _validate_feature_rows(
        training_feature_rows, train_ids, features, training_cutoff=cutoff
    )
    forecast_rows = _validate_feature_rows(forecast_feature_rows, holdout_ids, features)

    kickoff = {
        row["fixture_id"]: _timestamp(row["kickoff_at_utc"], f"{row['fixture_id']}.kickoff_at_utc")
        for row in holdout_manifest["rows"]
    }
    for row in forecast_rows:
        generated = _timestamp(row["forecast_generated_at_utc"], "forecast_generated_at_utc")
        if generated >= kickoff[row["fixture_id"]]:
            raise ValueError(f"forecast feature snapshot for {row['fixture_id']} is not strictly before kickoff")

    payload = {
        "schema": _SCHEMA,
        "training_manifest_fingerprint": training_manifest["manifest_fingerprint"],
        "holdout_manifest_fingerprint": holdout_manifest["manifest_fingerprint"],
        "training_cutoff_utc": cutoff.isoformat().replace("+00:00", "Z"),
        "feature_catalogue": sorted(features),
        "training_fixture_count": len(train_ids),
        "holdout_fixture_count": len(holdout_ids),
        "training_feature_snapshot_count": len(train_rows),
        "forecast_feature_snapshot_count": len(forecast_rows),
        "training_feature_snapshots": train_rows,
        "forecast_feature_snapshots": forecast_rows,
        "training_holdout_fixture_overlap": False,
        "all_training_features_available_by_cutoff": True,
        "all_forecast_features_available_at_generation": True,
        "all_forecasts_generated_before_kickoff": True,
        "source_timestamps_authenticated": False,
        "feature_catalogue_completeness_verified": False,
        "real_data_validation": False,
        "research_only": True,
        "champion_selection_authorized": False,
        "forecasting_authorized": False,
        "production_authorized": False,
        "limitations": [
            "Source availability and observation timestamps are caller-supplied and are not authenticated against provider publication logs.",
            "The declared feature catalogue may omit features actually consumed by the model.",
            "The audit does not inspect model code, preprocessing, cached values, training jobs, or serialized model artifacts.",
            "The audit checks feature snapshot timing but cannot prove the model was trained only on eligible rows.",
        ],
    }
    fingerprint = hashlib.sha256(_canonical(payload).encode("utf-8")).hexdigest()
    return {**payload, "report_id": "pitfeature_" + fingerprint[:24], "report_fingerprint": fingerprint}
