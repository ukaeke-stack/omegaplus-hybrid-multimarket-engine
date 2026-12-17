"""Predeclared rolling-origin evaluation for Over 2.5 forecasts.

This module evaluates paired Brier improvement in chronological, non-overlapping
windows. It verifies that each supplied forecast timestamp precedes kickoff.
It does not independently prove that model training used only information
available at that timestamp; that remains a provenance and pipeline obligation.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
import hashlib
import json
import math


_SCHEMA = "omegaplus-rolling-origin-over25-evaluation-v1"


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


def _probability(value, field):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        raise ValueError(f"{field} must be a finite probability")
    value = float(value)
    if not 0 <= value <= 1:
        raise ValueError(f"{field} must be between zero and one")
    return value


def evaluate_rolling_origin_over25(
    holdout_manifest: Mapping,
    predictions: Sequence[Mapping],
    windows: Sequence[Mapping],
    *,
    baseline_model_fingerprint: str,
    candidate_model_fingerprint: str,
    minimum_fixtures_per_window: int = 30,
    minimum_windows: int = 3,
) -> dict:
    """Evaluate paired Over 2.5 Brier improvement across ordered time windows.

    Window objects have exactly: window_id, start_utc, end_utc. Boundaries
    are start-inclusive and end-exclusive. Every holdout fixture and forecast
    must occur in exactly one predeclared window.
    """
    from .dataset_provenance import verify_dataset_manifest

    if not isinstance(holdout_manifest, Mapping) or not verify_dataset_manifest(holdout_manifest):
        raise ValueError("holdout manifest is invalid")
    metadata = holdout_manifest["metadata"]
    if metadata["dataset_role"] != "holdout" or metadata["label_schema"] != "full_time_goals_v1":
        raise ValueError("a full_time_goals_v1 holdout manifest is required")
    for field, value in (
        ("baseline_model_fingerprint", baseline_model_fingerprint),
        ("candidate_model_fingerprint", candidate_model_fingerprint),
    ):
        if not isinstance(value, str) or len(value) != 64 or any(c not in "0123456789abcdef" for c in value):
            raise ValueError(f"{field} must be a lowercase SHA-256 fingerprint")
    if baseline_model_fingerprint == candidate_model_fingerprint:
        raise ValueError("baseline and candidate model fingerprints must differ")
    for field, value in (("minimum_fixtures_per_window", minimum_fixtures_per_window), ("minimum_windows", minimum_windows)):
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ValueError(f"{field} must be a positive integer")
    if not isinstance(windows, Sequence) or isinstance(windows, (str, bytes)) or len(windows) < minimum_windows:
        raise ValueError("insufficient rolling-origin windows")
    if not isinstance(predictions, Sequence) or isinstance(predictions, (str, bytes)):
        raise ValueError("predictions must be a sequence")

    parsed_windows = []
    seen_window_ids = set()
    for index, raw in enumerate(windows):
        if not isinstance(raw, Mapping) or set(raw) != {"window_id", "start_utc", "end_utc"}:
            raise ValueError(f"window {index} does not match exact window schema")
        window_id = raw["window_id"]
        if not isinstance(window_id, str) or not window_id.strip() or window_id.strip() in seen_window_ids:
            raise ValueError(f"window {index} has invalid or duplicate window_id")
        seen_window_ids.add(window_id.strip())
        start = _timestamp(raw["start_utc"], f"windows[{index}].start_utc")
        end = _timestamp(raw["end_utc"], f"windows[{index}].end_utc")
        if start >= end:
            raise ValueError(f"window {window_id} must have positive duration")
        if parsed_windows and start < parsed_windows[-1]["end"]:
            raise ValueError("rolling-origin windows must be chronological and non-overlapping")
        parsed_windows.append({"window_id": window_id.strip(), "start": start, "end": end})

    manifest_start = _timestamp(metadata["window_start_utc"], "manifest.window_start_utc")
    manifest_end = _timestamp(metadata["window_end_utc"], "manifest.window_end_utc")
    if parsed_windows[0]["start"] > manifest_start or parsed_windows[-1]["end"] < manifest_end:
        raise ValueError("rolling-origin windows must cover the complete holdout manifest window")

    targets = {}
    kickoff_times = {}
    for row in holdout_manifest["rows"]:
        goals = row["target"]
        if isinstance(goals, bool) or not isinstance(goals, (int, float)) or not math.isfinite(float(goals)) or goals < 0 or not float(goals).is_integer():
            raise ValueError(f"fixture {row['fixture_id']} target must be finite non-negative integer goals")
        targets[row["fixture_id"]] = int(goals > 2)
        kickoff_times[row["fixture_id"]] = _timestamp(row["kickoff_at_utc"], f"{row['fixture_id']}.kickoff_at_utc")

    prediction_map = {}
    for index, row in enumerate(predictions):
        if not isinstance(row, Mapping) or set(row) != {"fixture_id", "baseline_probability", "candidate_probability", "generated_at_utc"}:
            raise ValueError(f"prediction {index} does not match exact prediction schema")
        fixture_id = row["fixture_id"]
        if not isinstance(fixture_id, str) or not fixture_id.strip() or fixture_id in prediction_map:
            raise ValueError(f"prediction {index} has invalid or duplicate fixture_id")
        if fixture_id not in targets:
            raise ValueError(f"prediction {index} references a fixture outside holdout")
        generated = _timestamp(row["generated_at_utc"], f"{fixture_id}.generated_at_utc")
        if generated >= kickoff_times[fixture_id]:
            raise ValueError(f"forecast for {fixture_id} was not generated before kickoff")
        prediction_map[fixture_id] = (
            _probability(row["baseline_probability"], f"{fixture_id}.baseline_probability"),
            _probability(row["candidate_probability"], f"{fixture_id}.candidate_probability"),
            generated,
        )
    if set(prediction_map) != set(targets):
        raise ValueError("prediction fixture coverage must exactly match holdout fixtures")

    by_window = {window["window_id"]: [] for window in parsed_windows}
    fixture_window = {}
    for fixture_id, kickoff in kickoff_times.items():
        matches = [w for w in parsed_windows if w["start"] <= kickoff < w["end"]]
        if len(matches) != 1:
            raise ValueError(f"fixture {fixture_id} must belong to exactly one rolling-origin window")
        window_id = matches[0]["window_id"]
        by_window[window_id].append(fixture_id)
        fixture_window[fixture_id] = window_id

    reports = []
    all_deltas = []
    for window in parsed_windows:
        fixture_ids = sorted(by_window[window["window_id"]])
        if len(fixture_ids) < minimum_fixtures_per_window:
            raise ValueError(f"window {window['window_id']} is below minimum_fixtures_per_window")
        deltas = []
        baseline_losses = []
        candidate_losses = []
        for fixture_id in fixture_ids:
            base, candidate, _ = prediction_map[fixture_id]
            outcome = targets[fixture_id]
            base_loss = (base - outcome) ** 2
            candidate_loss = (candidate - outcome) ** 2
            baseline_losses.append(base_loss)
            candidate_losses.append(candidate_loss)
            deltas.append(base_loss - candidate_loss)
        improvement = math.fsum(deltas) / len(deltas)
        all_deltas.extend(deltas)
        reports.append({
            "window_id": window["window_id"],
            "start_utc": window["start"].isoformat().replace("+00:00", "Z"),
            "end_utc": window["end"].isoformat().replace("+00:00", "Z"),
            "fixture_count": len(fixture_ids),
            "baseline_brier": math.fsum(baseline_losses) / len(fixture_ids),
            "candidate_brier": math.fsum(candidate_losses) / len(fixture_ids),
            "brier_improvement": improvement,
            "candidate_better": improvement > 0,
        })

    total = len(all_deltas)
    aggregate = math.fsum(all_deltas) / total
    positive_windows = sum(item["candidate_better"] for item in reports)
    payload = {
        "schema": _SCHEMA,
        "market": "over_2_5_full_time_goals",
        "metric": "paired_brier_score_improvement",
        "holdout_manifest_fingerprint": holdout_manifest["manifest_fingerprint"],
        "baseline_model_fingerprint": baseline_model_fingerprint,
        "candidate_model_fingerprint": candidate_model_fingerprint,
        "window_count": len(reports),
        "fixture_count": total,
        "windows": reports,
        "aggregate_fixture_weighted_brier_improvement": aggregate,
        "positive_improvement_window_count": positive_windows,
        "positive_improvement_window_rate": positive_windows / len(reports),
        "all_windows_improved": positive_windows == len(reports),
        "forecast_generated_before_kickoff": True,
        "fixture_window_coverage_exact": True,
        "research_only": True,
        "real_data_validation": False,
        "champion_selection_authorized": False,
        "forecasting_authorized": False,
        "production_authorized": False,
        "limitations": [
            "Forecast generation timestamps are caller-supplied; the evaluator does not prove that model parameters or features were point-in-time valid.",
            "The evaluator does not prove that training data were restricted to information available before each forecast origin.",
            "Windows must be predeclared; selecting windows after inspecting outcomes can bias conclusions.",
            "Window-level Brier improvements are descriptive and no multiplicity-adjusted significance test is performed.",
            "The aggregate is fixture-weighted; it can be dominated by larger windows.",
            "A rolling-origin result on caller-supplied holdout data is not source authentication, label verification, or evidence of generalization to future seasons.",
        ],
    }
    fingerprint = hashlib.sha256(_canonical(payload).encode("utf-8")).hexdigest()
    return {**payload, "report_id": "rollingorigin_" + fingerprint[:24], "report_fingerprint": fingerprint}
