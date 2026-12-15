"""Read-only representativeness and sampling-bias audit for football datasets.

The audit evaluates declared competition/season/month expectations, team and
home/away coverage, per-market label balance, and feature-source concentration.
It is a research-data diagnostic, not a model-quality or deployment approval.
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from datetime import datetime
import hashlib
import json
import math
from typing import Any


def _utc(value: object, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty ISO-8601 timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field} must be a valid ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must include a timezone")
    return parsed


def _hash(value: object) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _ratio(count: int, total: int) -> float:
    return round(count / total, 8) if total else 0.0


def audit_dataset_representativeness(
    dataset: Mapping[str, Any],
    *,
    minimum_competition_season_coverage: float = 0.70,
    minimum_month_coverage: float = 0.70,
    minimum_distinct_teams: int = 8,
    maximum_competition_share: float = 0.60,
    maximum_source_share: float = 0.80,
    maximum_binary_label_share: float = 0.80,
) -> dict[str, Any]:
    """Audit declared representativeness dimensions without changing input.

    Required dataset keys:
      splits: train/validation/test rows. Each row has target_match_id,
        competition_id, season, target_kickoff_utc, home_team_id,
        away_team_id, market_labels (mapping market -> binary/categorical
        outcome), and feature_provenance (mapping family -> source entries).
      expected_competition_seasons: list of {competition_id, season,
        expected_match_count}.
      expected_months: list of YYYY-MM strings representing required periods.
    """
    for name, value in (
        ("minimum_competition_season_coverage", minimum_competition_season_coverage),
        ("minimum_month_coverage", minimum_month_coverage),
        ("maximum_competition_share", maximum_competition_share),
        ("maximum_source_share", maximum_source_share),
        ("maximum_binary_label_share", maximum_binary_label_share),
    ):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)) or not 0 <= value <= 1:
            raise ValueError(f"{name} must be between zero and one")
    if isinstance(minimum_distinct_teams, bool) or not isinstance(minimum_distinct_teams, int) or minimum_distinct_teams < 2:
        raise ValueError("minimum_distinct_teams must be an integer of at least two")

    expected = dataset.get("expected_competition_seasons")
    if not isinstance(expected, list) or not expected:
        raise ValueError("expected_competition_seasons must be a non-empty list")
    expected_counts: dict[tuple[str, str], int] = {}
    for index, item in enumerate(expected):
        if not isinstance(item, Mapping):
            raise ValueError(f"expected_competition_seasons[{index}] must be an object")
        competition, season, count = item.get("competition_id"), item.get("season"), item.get("expected_match_count")
        if not isinstance(competition, str) or not competition.strip() or not isinstance(season, str) or not season.strip():
            raise ValueError(f"expected_competition_seasons[{index}] requires competition_id and season")
        if isinstance(count, bool) or not isinstance(count, int) or count <= 0:
            raise ValueError(f"expected_competition_seasons[{index}].expected_match_count must be positive")
        key = (competition, season)
        if key in expected_counts:
            raise ValueError(f"duplicate expected competition-season: {competition}:{season}")
        expected_counts[key] = count

    expected_months = dataset.get("expected_months")
    if not isinstance(expected_months, list) or not expected_months:
        raise ValueError("expected_months must be a non-empty list")
    if any(not isinstance(month, str) or len(month) != 7 or month[4] != "-" or not month[:4].isdigit() or not month[5:].isdigit() or not 1 <= int(month[5:]) <= 12 for month in expected_months):
        raise ValueError("expected_months entries must use YYYY-MM")
    if len(set(expected_months)) != len(expected_months):
        raise ValueError("expected_months must not contain duplicates")

    splits = dataset.get("splits")
    if not isinstance(splits, Mapping) or set(splits) != {"train", "validation", "test"}:
        raise ValueError("dataset must contain exactly train, validation, and test splits")

    rows: list[tuple[str, Mapping[str, Any]]] = []
    ids: set[str] = set()
    for split in ("train", "validation", "test"):
        batch = splits[split]
        if not isinstance(batch, list):
            raise ValueError(f"{split} must be a list")
        for index, row in enumerate(batch):
            if not isinstance(row, Mapping):
                raise ValueError(f"{split}[{index}] must be an object")
            target = row.get("target_match_id")
            if not isinstance(target, str) or not target.strip() or target in ids:
                raise ValueError(f"{split}[{index}] has a missing or duplicate target_match_id")
            ids.add(target)
            for field in ("competition_id", "season", "home_team_id", "away_team_id"):
                if not isinstance(row.get(field), str) or not row[field].strip():
                    raise ValueError(f"{split}[{index}].{field} must be a non-empty string")
            if row["home_team_id"] == row["away_team_id"]:
                raise ValueError(f"{split}[{index}] home and away teams must differ")
            _utc(row.get("target_kickoff_utc"), f"{split}[{index}].target_kickoff_utc")
            if not isinstance(row.get("market_labels"), Mapping) or not row["market_labels"]:
                raise ValueError(f"{split}[{index}].market_labels must be a non-empty mapping")
            if not isinstance(row.get("feature_provenance"), Mapping):
                raise ValueError(f"{split}[{index}].feature_provenance must be a mapping")
            rows.append((split, row))

    violations: list[str] = []
    observed_competitions = Counter((r["competition_id"], r["season"]) for _, r in rows)
    coverage_entries = []
    for key, expected_count in sorted(expected_counts.items()):
        observed = observed_competitions[key]
        coverage = _ratio(observed, expected_count)
        if observed > expected_count:
            violations.append(f"observed_exceeds_declared_expected:{key[0]}:{key[1]}")
        if coverage < minimum_competition_season_coverage:
            violations.append(f"competition_season_underrepresented:{key[0]}:{key[1]}")
        coverage_entries.append({
            "competition_id": key[0], "season": key[1],
            "expected_match_count": expected_count, "observed_match_count": observed,
            "coverage_ratio": coverage,
        })
    undeclared = sorted(set(observed_competitions) - set(expected_counts))
    for competition, season in undeclared:
        violations.append(f"undeclared_competition_season:{competition}:{season}")

    month_counts: Counter[str] = Counter()
    competition_counts: Counter[str] = Counter()
    team_counts: Counter[str] = Counter()
    source_counts: Counter[str] = Counter()
    market_counts: dict[str, Counter[str]] = {}
    total_source_entries = 0
    for _, row in rows:
        kickoff = _utc(row["target_kickoff_utc"], "target_kickoff_utc")
        month_counts[kickoff.strftime("%Y-%m")] += 1
        competition_counts[row["competition_id"]] += 1
        team_counts[row["home_team_id"]] += 1
        team_counts[row["away_team_id"]] += 1
        for market, outcome in row["market_labels"].items():
            if not isinstance(market, str) or not market.strip() or isinstance(outcome, (dict, list)):
                raise ValueError("market_labels must map non-empty market names to scalar outcomes")
            if outcome is None or isinstance(outcome, float) and not math.isfinite(outcome):
                raise ValueError(f"market label {market} has an invalid outcome")
            market_counts.setdefault(market, Counter())[str(outcome)] += 1
        for entries in row["feature_provenance"].values():
            if not isinstance(entries, list):
                raise ValueError("feature_provenance values must be lists")
            for entry in entries:
                if not isinstance(entry, Mapping) or not isinstance(entry.get("source_id"), str) or not entry["source_id"].strip():
                    raise ValueError("each feature provenance entry requires source_id")
                source_counts[entry["source_id"]] += 1
                total_source_entries += 1

    month_entries = []
    for month in sorted(expected_months):
        observed = month_counts[month]
        if observed == 0:
            violations.append(f"missing_calendar_month:{month}")
        month_entries.append({"month": month, "observed_match_count": observed, "present": observed > 0})
    present_month_ratio = _ratio(sum(1 for m in expected_months if month_counts[m] > 0), len(expected_months))
    if present_month_ratio < minimum_month_coverage:
        violations.append("calendar_period_coverage_below_threshold")

    total_rows = len(rows)
    competition_share = {
        key: _ratio(count, total_rows) for key, count in sorted(competition_counts.items())
    }
    for competition, share in competition_share.items():
        if share > maximum_competition_share:
            violations.append(f"competition_concentration_above_threshold:{competition}")

    distinct_teams = len(team_counts)
    if distinct_teams < minimum_distinct_teams:
        violations.append("distinct_team_coverage_below_threshold")

    source_share = {
        key: _ratio(count, total_source_entries) for key, count in sorted(source_counts.items())
    }
    for source, share in source_share.items():
        if share > maximum_source_share:
            violations.append(f"feature_source_concentration_above_threshold:{source}")

    market_reports = {}
    for market, counts in sorted(market_counts.items()):
        total = sum(counts.values())
        distribution = {outcome: _ratio(count, total) for outcome, count in sorted(counts.items())}
        dominant_outcome, dominant_share = max(distribution.items(), key=lambda item: (item[1], item[0]))
        is_binary = set(counts).issubset({"0", "1"}) and len(counts) <= 2
        if is_binary and dominant_share > maximum_binary_label_share:
            violations.append(f"binary_market_label_imbalance:{market}")
        market_reports[market] = {
            "label_count": total, "outcome_distribution": distribution,
            "dominant_outcome": dominant_outcome, "dominant_outcome_share": dominant_share,
            "binary_market": is_binary,
        }

    report: dict[str, Any] = {
        "representativeness_schema": "omegaplus-dataset-representativeness-v1",
        "dataset_fingerprint": dataset.get("dataset_fingerprint"),
        "row_count": total_rows,
        "competition_season_coverage": coverage_entries,
        "calendar_coverage": {
            "expected_month_count": len(expected_months),
            "present_month_count": sum(1 for m in expected_months if month_counts[m] > 0),
            "present_month_ratio": present_month_ratio,
            "months": month_entries,
        },
        "competition_distribution": competition_share,
        "team_coverage": {
            "distinct_team_count": distinct_teams,
            "minimum_required_distinct_teams": minimum_distinct_teams,
            "team_match_participations": dict(sorted(team_counts.items())),
        },
        "feature_source_distribution": {
            "source_entry_count": total_source_entries,
            "source_share": source_share,
        },
        "market_label_distributions": market_reports,
        "thresholds": {
            "minimum_competition_season_coverage": minimum_competition_season_coverage,
            "minimum_month_coverage": minimum_month_coverage,
            "maximum_competition_share": maximum_competition_share,
            "maximum_source_share": maximum_source_share,
            "maximum_binary_label_share": maximum_binary_label_share,
            "minimum_distinct_teams": minimum_distinct_teams,
        },
        "violations": sorted(set(violations)),
        "passed": not violations,
        "assessment_scope": "declared_sampling_representativeness_only",
        "data_modified": False,
        "model_training_authorized": False,
        "model_evaluation_authorized": False,
        "forecasting_authorized": False,
        "production_ready": False,
    }
    report["report_fingerprint"] = _hash(report)
    return report
