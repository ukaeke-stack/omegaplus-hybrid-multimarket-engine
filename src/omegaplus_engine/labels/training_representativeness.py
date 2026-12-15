"""Sampling concentration and cross-split representativeness diagnostics.

The audit describes the observed dataset only. Without an external eligible-
fixture population frame, it cannot estimate population sampling bias.
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from datetime import datetime
import hashlib
import json
import math
from typing import Any

_SPLITS = ("train", "validation", "test")
_POLICY_KEYS = (
    "maximum_top_competition_share",
    "maximum_top_team_appearance_share",
    "maximum_top_calendar_year_share",
    "maximum_competition_distribution_tvd",
    "maximum_over_class_rate_gap",
)


def _hash(value: object) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _rate(value: object, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)) or not 0 <= value <= 1:
        raise ValueError(f"{name} must be a finite number between zero and one")
    return float(value)


def _year(value: object, split: str, target: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{split}.{target}.target_kickoff_utc must be an ISO-8601 timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{split}.{target}.target_kickoff_utc is invalid") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{split}.{target}.target_kickoff_utc must include a timezone")
    return str(parsed.year)


def _distribution_distance(left: Counter[str], right: Counter[str]) -> float:
    left_total, right_total = sum(left.values()), sum(right.values())
    if not left_total or not right_total:
        return 1.0
    keys = set(left) | set(right)
    return round(0.5 * sum(abs(left[key] / left_total - right[key] / right_total) for key in keys), 8)


def audit_training_dataset_representativeness(
    dataset: Mapping[str, Any], *, policy: Mapping[str, Any]
) -> dict[str, Any]:
    """Measure concentration and train/validation/test distribution drift."""
    if not isinstance(policy, Mapping) or set(policy) != set(_POLICY_KEYS):
        raise ValueError(f"policy must contain exactly: {', '.join(_POLICY_KEYS)}")
    thresholds = {key: _rate(policy[key], key) for key in _POLICY_KEYS}
    dataset_fp = dataset.get("dataset_fingerprint")
    if not isinstance(dataset_fp, str) or not dataset_fp:
        raise ValueError("dataset must have a non-empty dataset_fingerprint")
    splits = dataset.get("splits")
    if not isinstance(splits, Mapping) or set(splits) != set(_SPLITS):
        raise ValueError("dataset must contain exactly train, validation, and test splits")

    reports: dict[str, Any] = {}
    competitions: dict[str, Counter[str]] = {}
    over_rates: dict[str, float] = {}
    failures: list[str] = []

    for split in _SPLITS:
        rows = splits[split]
        if not isinstance(rows, list) or any(not isinstance(row, Mapping) for row in rows):
            raise ValueError(f"{split} must contain materialized example mappings")
        comp_counts: Counter[str] = Counter()
        team_counts: Counter[str] = Counter()
        year_counts: Counter[str] = Counter()
        labels: Counter[str] = Counter()
        for row in rows:
            target = row.get("target_match_id")
            if not isinstance(target, str) or not target:
                raise ValueError(f"{split} row has no target_match_id")
            competition = row.get("competition_id")
            comp_counts[str(competition) if isinstance(competition, str) and competition else "unknown"] += 1
            for field in ("home_team_id", "away_team_id"):
                team = row.get(field)
                if isinstance(team, str) and team:
                    team_counts[team] += 1
                else:
                    team_counts["unknown"] += 1
            year_counts[_year(row.get("target_kickoff_utc"), split, target)] += 1
            label = row.get("label")
            if label not in (0, 1):
                raise ValueError(f"{split} row {target} has a non-binary label")
            labels["over" if label == 1 else "under"] += 1

        count = len(rows)
        top_comp = max(comp_counts.values(), default=0) / count if count else 1.0
        team_appearances = sum(team_counts.values())
        top_team = max(team_counts.values(), default=0) / team_appearances if team_appearances else 1.0
        top_year = max(year_counts.values(), default=0) / count if count else 1.0
        over_rate = labels["over"] / count if count else 0.0
        over_rates[split] = over_rate
        competitions[split] = comp_counts
        reports[split] = {
            "example_count": count,
            "competition_counts": dict(sorted(comp_counts.items())),
            "team_appearance_counts": dict(sorted(team_counts.items())),
            "calendar_year_counts": dict(sorted(year_counts.items())),
            "class_counts": {"under": labels["under"], "over": labels["over"]},
            "top_competition_share": round(top_comp, 8),
            "top_team_appearance_share": round(top_team, 8),
            "top_calendar_year_share": round(top_year, 8),
            "over_class_rate": round(over_rate, 8),
        }
        if top_comp > thresholds["maximum_top_competition_share"]:
            failures.append(f"{split}:top_competition_share_exceeded")
        if top_team > thresholds["maximum_top_team_appearance_share"]:
            failures.append(f"{split}:top_team_appearance_share_exceeded")
        if top_year > thresholds["maximum_top_calendar_year_share"]:
            failures.append(f"{split}:top_calendar_year_share_exceeded")

    drift: dict[str, float] = {}
    for left, right in (("train", "validation"), ("validation", "test"), ("train", "test")):
        distance = _distribution_distance(competitions[left], competitions[right])
        drift[f"{left}_vs_{right}_competition_tvd"] = distance
        if distance > thresholds["maximum_competition_distribution_tvd"]:
            failures.append(f"{left}_vs_{right}:competition_distribution_tvd_exceeded")
    class_gap = round(max(over_rates.values()) - min(over_rates.values()), 8)
    if class_gap > thresholds["maximum_over_class_rate_gap"]:
        failures.append("cross_split_over_class_rate_gap_exceeded")

    payload = {
        "representativeness_schema": "omegaplus-training-dataset-representativeness-v1",
        "dataset_fingerprint": dataset_fp,
        "policy": thresholds,
        "splits": reports,
        "competition_distribution_tvd": drift,
        "cross_split_over_class_rate_gap": class_gap,
        "passed": not failures,
        "failures": sorted(set(failures)),
        "population_sampling_bias_assessed": False,
        "external_fixture_population_frame_available": False,
        "country_coverage_assessed": False,
        "competition_season_continuity_assessed": False,
        "data_resampled_or_rebalanced": False,
        "data_modified": False,
        "model_training_authorized": False,
        "model_evaluation_authorized": False,
        "forecasting_authorized": False,
        "production_ready": False,
        "limitations": [
            "Concentration and distribution drift describe only the supplied sample.",
            "No external eligible-fixture population frame exists to quantify selection bias.",
            "Team appearance counts are not adjusted for league size, schedule structure, or team participation.",
            "Calendar year is not a competition-specific season.",
            "Passing thresholds do not prove the sample represents future fixtures or all target competitions.",
        ],
    }
    payload["representativeness_report_fingerprint"] = _hash(payload)
    return payload
