"""Chronological calibration stability diagnostics for Over 2.5 forecasts.

Rows are assigned to fixed-duration UTC windows anchored at the earliest
observation. Results are descriptive: this module does not tune probabilities,
infer causal drift, or establish chronological holdout custody.
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
import hashlib
import json
import math

_SCHEMA = "omegaplus-over25-temporal-calibration-v1"


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False)


def _utc_timestamp(value: object, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be an ISO-8601 timestamp with timezone")
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field} must be an ISO-8601 timestamp with timezone") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must include a timezone offset")
    return parsed.astimezone(timezone.utc)


def _metrics(rows: list[dict], bin_count: int) -> dict:
    n = len(rows)
    positives = sum(row["target_over_2_5"] for row in rows)
    prevalence = positives / n
    brier = sum((row["probability"] - row["target_over_2_5"]) ** 2
                for row in rows) / n
    buckets = [[] for _ in range(bin_count)]
    for row in rows:
        index = min(int(row["probability"] * bin_count), bin_count - 1)
        buckets[index].append(row)
    ece = 0.0
    mce = 0.0
    for bucket in buckets:
        if not bucket:
            continue
        mean_p = sum(row["probability"] for row in bucket) / len(bucket)
        observed = sum(row["target_over_2_5"] for row in bucket) / len(bucket)
        gap = abs(mean_p - observed)
        ece += len(bucket) / n * gap
        mce = max(mce, gap)
    return {
        "sample_size": n,
        "positive_rate": prevalence,
        "brier_score": brier,
        "expected_calibration_error": ece,
        "maximum_calibration_error": mce,
    }


def evaluate_temporal_over25_calibration(
    rows: Sequence[Mapping],
    *,
    window_days: int = 30,
    minimum_group_size: int = 30,
    bin_count: int = 10,
) -> dict:
    """Report calibration metrics by competition-season and chronological window.

    The window origin is the earliest UTC kickoff in the supplied dataset.
    Undersized or single-class groups are retained as non-evaluable records.
    """
    if not isinstance(rows, Sequence) or isinstance(rows, (str, bytes)) or not rows:
        raise ValueError("rows must be a non-empty sequence")
    if isinstance(window_days, bool) or not isinstance(window_days, int) or window_days < 1:
        raise ValueError("window_days must be a positive integer")
    if (isinstance(minimum_group_size, bool)
            or not isinstance(minimum_group_size, int) or minimum_group_size < 2):
        raise ValueError("minimum_group_size must be an integer of at least two")
    if isinstance(bin_count, bool) or not isinstance(bin_count, int) or not 2 <= bin_count <= 20:
        raise ValueError("bin_count must be an integer from 2 through 20")

    normalized = []
    seen = set()
    expected = {"fixture_id", "competition_season_id", "kickoff_utc",
                "target_over_2_5", "probability"}
    for index, raw in enumerate(rows):
        if not isinstance(raw, Mapping) or set(raw) != expected:
            raise ValueError(f"row {index} does not match the exact temporal calibration schema")
        fixture_id = raw["fixture_id"]
        group_id = raw["competition_season_id"]
        if not isinstance(fixture_id, str) or not fixture_id.strip():
            raise ValueError(f"rows[{index}].fixture_id must be non-empty")
        if not isinstance(group_id, str) or not group_id.strip():
            raise ValueError(f"rows[{index}].competition_season_id must be non-empty")
        fixture_id, group_id = fixture_id.strip(), group_id.strip()
        if fixture_id in seen:
            raise ValueError(f"duplicate fixture_id: {fixture_id}")
        seen.add(fixture_id)
        target = raw["target_over_2_5"]
        if type(target) is not int or target not in (0, 1):
            raise ValueError(f"rows[{index}].target_over_2_5 must be integer 0 or 1")
        probability = raw["probability"]
        if isinstance(probability, bool) or not isinstance(probability, (int, float)):
            raise ValueError(f"rows[{index}].probability must be a finite probability")
        probability = float(probability)
        if not math.isfinite(probability) or not 0.0 <= probability <= 1.0:
            raise ValueError(f"rows[{index}].probability must be a finite probability")
        kickoff = _utc_timestamp(raw["kickoff_utc"], f"rows[{index}].kickoff_utc")
        normalized.append({
            "fixture_id": fixture_id, "competition_season_id": group_id,
            "kickoff_utc": kickoff.isoformat().replace("+00:00", "Z"),
            "_kickoff": kickoff, "target_over_2_5": target,
            "probability": probability,
        })

    normalized.sort(key=lambda row: (row["_kickoff"], row["competition_season_id"],
                                     row["fixture_id"]))
    origin = normalized[0]["_kickoff"]
    seconds_per_window = window_days * 86400
    grouped = defaultdict(list)
    for row in normalized:
        window_index = int((row["_kickoff"] - origin).total_seconds() // seconds_per_window)
        grouped[(row["competition_season_id"], window_index)].append(row)

    group_reports = []
    by_competition = defaultdict(list)
    for (competition_season_id, window_index), members in sorted(grouped.items()):
        start = origin.timestamp() + window_index * seconds_per_window
        end = start + seconds_per_window
        base = {
            "competition_season_id": competition_season_id,
            "window_index": window_index,
            "window_start_utc": datetime.fromtimestamp(start, timezone.utc).isoformat().replace("+00:00", "Z"),
            "window_end_utc_exclusive": datetime.fromtimestamp(end, timezone.utc).isoformat().replace("+00:00", "Z"),
            "sample_size": len(members),
        }
        positives = sum(row["target_over_2_5"] for row in members)
        if len(members) < minimum_group_size:
            report = {**base, "status": "not_evaluable",
                      "reason": "below_minimum_group_size", "metrics": None}
        elif positives == 0 or positives == len(members):
            report = {**base, "status": "not_evaluable",
                      "reason": "single_target_class", "metrics": None}
        else:
            clean = [{key: row[key] for key in (
                "fixture_id", "target_over_2_5", "probability"
            )} for row in members]
            report = {**base, "status": "evaluated",
                      "reason": None, "metrics": _metrics(clean, bin_count)}
            by_competition[competition_season_id].append(report)
        group_reports.append(report)

    changes = []
    for competition_season_id, reports in sorted(by_competition.items()):
        reports.sort(key=lambda report: report["window_index"])
        for previous, current in zip(reports, reports[1:]):
            changes.append({
                "competition_season_id": competition_season_id,
                "from_window_index": previous["window_index"],
                "to_window_index": current["window_index"],
                "brier_score_change": (
                    current["metrics"]["brier_score"] - previous["metrics"]["brier_score"]
                ),
                "ece_change": (
                    current["metrics"]["expected_calibration_error"]
                    - previous["metrics"]["expected_calibration_error"]
                ),
                "mce_change": (
                    current["metrics"]["maximum_calibration_error"]
                    - previous["metrics"]["maximum_calibration_error"]
                ),
                "interpretation": "descriptive_adjacent_evaluable_windows_only",
            })

    fingerprint_rows = [{key: row[key] for key in (
        "fixture_id", "competition_season_id", "kickoff_utc",
        "target_over_2_5", "probability"
    )} for row in normalized]
    report = {
        "report_schema": "omegaplus-over25-temporal-calibration-report-v1",
        "input_fingerprint": hashlib.sha256(_canonical({
            "schema": _SCHEMA, "rows": fingerprint_rows,
            "window_days": window_days, "minimum_group_size": minimum_group_size,
            "bin_count": bin_count,
        }).encode("utf-8")).hexdigest(),
        "market": "over_2_5_total_match_goals",
        "sample_size": len(normalized),
        "competition_season_count": len({row["competition_season_id"] for row in normalized}),
        "window_origin_utc": origin.isoformat().replace("+00:00", "Z"),
        "window_days": window_days,
        "minimum_group_size": minimum_group_size,
        "bin_count": bin_count,
        "window_reports": group_reports,
        "adjacent_window_changes": changes,
        "windows_are_non_overlapping": True,
        "window_origin_is_dataset_dependent": True,
        "calibration_drift_significance_tested": False,
        "temporal_holdout_custody_verified": False,
        "source_authenticity_verified": False,
        "research_only": True,
        "forecasting_authorized": False,
        "production_authorized": False,
    }
    report["report_fingerprint"] = hashlib.sha256(
        _canonical(report).encode("utf-8")
    ).hexdigest()
    return report
