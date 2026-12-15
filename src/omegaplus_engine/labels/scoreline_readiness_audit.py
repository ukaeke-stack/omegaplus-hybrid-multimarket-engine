"""Pre-training integrity and readiness audit for governed scoreline datasets.

The audit is diagnostic only. It never authorizes model fitting, evaluation,
forecasting, production use, or activation of an additional betting market.
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from datetime import datetime, timezone
import hashlib
import json
import math
import re

_SPLITS = ("train", "validation", "test")
_SHA256 = re.compile(r"[0-9a-f]{64}")
_SUSPICIOUS_FEATURE = re.compile(
    r"(^|_)(target|label|result|result_status|scoreline|final_score|"
    r"post_match|settled|settlement|home_goals|away_goals)(_|$)",
    re.IGNORECASE,
)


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


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False)


def _flatten_numeric(value: object, prefix: str = "") -> dict[str, float | None]:
    if not isinstance(value, Mapping):
        raise ValueError("each example features field must be a mapping")
    flattened: dict[str, float | None] = {}
    for key, item in value.items():
        if not isinstance(key, str) or not key.strip():
            raise ValueError("feature names must be non-empty strings")
        name = f"{prefix}.{key}" if prefix else key
        if isinstance(item, Mapping):
            flattened.update(_flatten_numeric(item, name))
        elif item is None:
            flattened[name] = None
        elif isinstance(item, bool) or not isinstance(item, (int, float)):
            raise ValueError(f"feature {name} is not numeric or null")
        elif not math.isfinite(float(item)):
            raise ValueError(f"feature {name} contains a non-finite value")
        else:
            flattened[name] = float(item)
    return flattened


def audit_dixon_coles_dataset_readiness(
    dataset: Mapping[str, object],
    *,
    minimum_train_examples: int = 500,
    minimum_validation_examples: int = 100,
    minimum_test_examples: int = 100,
) -> dict[str, object]:
    """Audit structural integrity, feature quality, split chronology and risks."""
    if not isinstance(dataset, Mapping):
        raise ValueError("dataset must be a mapping")
    if dataset.get("dataset_schema") != "omegaplus-dixon-coles-scoreline-training-dataset-v1":
        raise ValueError("unsupported Dixon-Coles training dataset schema")
    if dataset.get("model_target") != "dixon_coles_full_time_scoreline":
        raise ValueError("unsupported model target")
    if dataset.get("market_scope") != "over_2_5":
        raise ValueError("dataset must remain scoped to Over 2.5")
    fingerprint = dataset.get("dataset_fingerprint")
    if not isinstance(fingerprint, str) or _SHA256.fullmatch(fingerprint) is None:
        raise ValueError("dataset fingerprint must be a SHA-256 hex digest")
    thresholds = (minimum_train_examples, minimum_validation_examples,
                  minimum_test_examples)
    if any(isinstance(n, bool) or not isinstance(n, int) or n < 1 for n in thresholds):
        raise ValueError("minimum split thresholds must be positive integers")
    splits = dataset.get("splits")
    if not isinstance(splits, Mapping):
        raise ValueError("dataset splits must be a mapping")

    blockers: list[str] = []
    warnings: list[str] = []
    split_report: dict[str, object] = {}
    all_ids: set[str] = set()
    all_feature_rows: dict[str, dict[str, float | None]] = {}
    feature_names: set[str] = set()
    suspicious_names: set[str] = set()
    duplicate_vectors: Counter[str] = Counter()
    previous_max: datetime | None = None
    expected_thresholds = dict(zip(_SPLITS, thresholds))

    for split in _SPLITS:
        rows = splits.get(split)
        if not isinstance(rows, list):
            raise ValueError(f"{split} split must be a list")
        count = len(rows)
        if count < expected_thresholds[split]:
            blockers.append(
                f"{split} has {count} examples; minimum required is "
                f"{expected_thresholds[split]}"
            )
        if count == 0:
            blockers.append(f"{split} is empty")
        ids: set[str] = set()
        dates: list[datetime] = []
        vectors: list[dict[str, float | None]] = []
        for index, row in enumerate(rows):
            if not isinstance(row, Mapping):
                raise ValueError(f"{split}[{index}] must be a mapping")
            mid = row.get("target_match_id")
            if not isinstance(mid, str) or not mid.strip():
                raise ValueError(f"{split}[{index}] has no target_match_id")
            if mid in ids or mid in all_ids:
                raise ValueError(f"duplicate or cross-split target ID: {mid}")
            ids.add(mid)
            all_ids.add(mid)
            kickoff = _timestamp(row.get("target_kickoff_utc"),
                                  f"{split}[{mid}].target_kickoff_utc")
            dates.append(kickoff)
            target = row.get("target")
            if not isinstance(target, Mapping):
                raise ValueError(f"{split}[{mid}] has no scoreline target")
            for field in ("home_goals", "away_goals"):
                score = target.get(field)
                if isinstance(score, bool) or not isinstance(score, int) or score < 0:
                    raise ValueError(f"{split}[{mid}] has invalid {field}")
            vector = _flatten_numeric(row.get("features"), f"{split}[{mid}].features")
            all_feature_rows[mid] = vector
            vectors.append(vector)
            feature_names.update(vector)
            for name in vector:
                leaf = name.rsplit(".", 1)[-1]
                if _SUSPICIOUS_FEATURE.search(leaf):
                    suspicious_names.add(name)
            duplicate_vectors[_canonical(vector)] += 1

        if dates:
            min_date, max_date = min(dates), max(dates)
            if previous_max is not None and min_date <= previous_max:
                blockers.append(
                    f"{split} begins at or before the preceding split ends"
                )
            previous_max = max_date
        else:
            min_date = max_date = None

        split_report[split] = {
            "example_count": count,
            "unique_target_count": len(ids),
            "start_kickoff_utc": min_date.isoformat().replace("+00:00", "Z") if min_date else None,
            "end_kickoff_utc": max_date.isoformat().replace("+00:00", "Z") if max_date else None,
            "over_2_5_count": sum(
                int(row["target"]["home_goals"] + row["target"]["away_goals"] >= 3)
                for row in rows
            ),
        }

    if not feature_names:
        blockers.append("no feature columns were found")
    missingness: dict[str, object] = {}
    total_examples = sum(len(splits[s]) for s in _SPLITS)
    for name in sorted(feature_names):
        missing = sum(
            1 for vector in all_feature_rows.values()
            if name not in vector or vector[name] is None
        )
        present_values = [
            vector[name] for vector in all_feature_rows.values()
            if name in vector and vector[name] is not None
        ]
        unique_values = len(set(present_values))
        rate = missing / total_examples if total_examples else 1.0
        missingness[name] = {
            "missing_count": missing,
            "missing_rate": round(rate, 6),
            "unique_non_null_values": unique_values,
        }
        if rate == 1.0:
            blockers.append(f"feature {name} is entirely missing")
        elif rate > 0.20:
            warnings.append(f"feature {name} is more than 20% missing")
        if present_values and unique_values <= 1:
            warnings.append(f"feature {name} is constant or nearly constant")

    duplicate_count = sum(count - 1 for count in duplicate_vectors.values() if count > 1)
    if duplicate_count:
        warnings.append(
            f"{duplicate_count} examples share an identical complete feature vector"
        )
    if suspicious_names:
        blockers.append(
            "potential target/post-result leakage feature names require manual review: "
            + ", ".join(sorted(suspicious_names))
        )
    warnings.append(
        "Feature-name screening is heuristic; it cannot prove point-in-time availability "
        "or exclude leakage hidden inside feature values."
    )
    warnings.append(
        "Team identity, source licence validity, and source-rights authorization "
        "cannot be independently authenticated by this artifact-only audit."
    )

    ready = not blockers
    payload = {
        "audit_schema": "omegaplus-dixon-coles-readiness-audit-v1",
        "dataset_fingerprint": fingerprint,
        "split_report": split_report,
        "feature_count": len(feature_names),
        "feature_missingness": missingness,
        "identical_feature_vector_excess_count": duplicate_count,
        "potential_leakage_feature_names": sorted(suspicious_names),
        "blockers": blockers,
        "warnings": warnings,
        "readiness_status": "structurally_ready_for_governed_review" if ready else "blocked",
        "model_training_authorized": False,
        "model_evaluation_authorized": False,
        "forecasting_authorized": False,
        "additional_market_enabled": False,
        "production_ready": False,
    }
    payload["audit_fingerprint"] = hashlib.sha256(
        _canonical(payload).encode("utf-8")
    ).hexdigest()
    return payload
