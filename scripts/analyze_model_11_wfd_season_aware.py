"""Run a checksum-pinned, unordered MODEL-11 season-effects analysis.

This is a descriptive research run, not chronological validation or a forecast.
Example:
  python scripts/analyze_model_11_wfd_season_aware.py \\
    --input data/canonical-v2.csv \\
    --source-archive data/wfd-match-results-v1.0.0.zip \\
    --source-release-sha256 <archive-sha256> \\
    --expected-canonical-sha256 <canonical-csv-sha256> \\
    --approved-training-license CC0-1.0 \\
    --output artifacts/model-11-wfd-season-aware-analysis.json
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import date, datetime, timezone
import csv
import hashlib
import json
from pathlib import Path
import statistics
import time

from scipy.stats import spearmanr

from omegaplus_engine.data.adapters_wfd import WorldFootballDatabaseRecord
from omegaplus_engine.models.model_11_season_aware import fit_model_11_season_aware
from omegaplus_engine.models.model_11_snapshot_training import fit_model_11_unordered_historical_snapshot


def _parse_datetime(value: str) -> datetime | None:
    if not value:
        return None
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("canonical kickoff_utc values must be timezone-aware")
    return parsed


def load_snapshot(path: Path, *, expected_sha256: str):
    actual = hashlib.sha256(path.read_bytes()).hexdigest()
    if actual != expected_sha256.lower():
        raise ValueError("canonical snapshot SHA-256 does not match the expected digest")
    records = []
    licence_counts: Counter[str] = Counter()
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        required = {
            "match_id", "competition_id", "competition_name", "country", "season",
            "match_date", "kickoff_utc", "date_precision", "home_team", "away_team",
            "home_goals", "away_goals", "upstream_source", "upstream_source_url",
            "upstream_licence",
        }
        if reader.fieldnames is None or not required.issubset(reader.fieldnames):
            missing = sorted(required - set(reader.fieldnames or []))
            raise ValueError(f"canonical snapshot is missing required columns: {missing}")
        for line, row in enumerate(reader, start=2):
            raw_date = (row.get("match_date") or "").strip()
            record = WorldFootballDatabaseRecord(
                match_id=(row.get("match_id") or "").strip(),
                competition_id=(row.get("competition_id") or "").strip(),
                competition_name=(row.get("competition_name") or "").strip(),
                country=(row.get("country") or "").strip(),
                season=(row.get("season") or "").strip(),
                round=(row.get("round") or "").strip() or None,
                match_date=date.fromisoformat(raw_date) if raw_date else None,
                kickoff_utc=_parse_datetime((row.get("kickoff_utc") or "").strip()),
                date_precision=(row.get("date_precision") or "unknown").strip(),
                home_team=(row.get("home_team") or "").strip(),
                away_team=(row.get("away_team") or "").strip(),
                home_goals=int(row["home_goals"]),
                away_goals=int(row["away_goals"]),
                upstream_source=(row.get("upstream_source") or "").strip(),
                upstream_source_url=(row.get("upstream_source_url") or "").strip(),
                upstream_licence=(row.get("upstream_licence") or "").strip(),
                source_row_number=line,
            )
            records.append(record)
            licence_counts[record.upstream_licence] += 1
    if not records:
        raise ValueError("canonical snapshot contains no records")
    return records, actual, dict(sorted(licence_counts.items()))


def _correlation(left: dict[str, float], right: dict[str, float]) -> float | None:
    common = sorted(set(left) & set(right))
    if len(common) < 2:
        return None
    value = float(spearmanr([left[key] for key in common], [right[key] for key in common]).statistic)
    return value if value == value else None


def _quantiles(values: list[float]) -> dict[str, float | None]:
    if not values:
        return {"min": None, "p10": None, "median": None, "p90": None, "max": None}
    ordered = sorted(values)

    def percentile(fraction: float) -> float:
        position = (len(ordered) - 1) * fraction
        lower = int(position)
        upper = min(lower + 1, len(ordered) - 1)
        weight = position - lower
        return ordered[lower] * (1.0 - weight) + ordered[upper] * weight

    return {
        "min": ordered[0],
        "p10": percentile(0.10),
        "median": statistics.median(ordered),
        "p90": percentile(0.90),
        "max": ordered[-1],
    }



def _split_sample_stability(
    season_rows,
    *,
    source_release_sha256: str,
    canonical_snapshot_sha256: str,
    approved_training_licences: list[str],
    regularization: float,
    seeds: tuple[int, ...] = (17, 37, 73),
) -> list[dict]:
    """Compare independent deterministic unordered halves of one season group."""
    results = []
    for seed in seeds:
        halves = ([], [])
        for row in season_rows:
            digest = hashlib.sha256(f"{seed}:{row.match_id}".encode("utf-8")).digest()
            halves[digest[0] & 1].append(row)
        try:
            left, right = (
                fit_model_11_unordered_historical_snapshot(
                    half,
                    source_release_sha256=source_release_sha256,
                    canonical_snapshot_sha256=canonical_snapshot_sha256,
                    competition_id=season_rows[0].competition_id,
                    approved_training_licences=approved_training_licences,
                    regularization=regularization,
                    minimum_rows=20,
                )
                for half in halves
            )
        except (ValueError, PermissionError, RuntimeError, ArithmeticError) as exc:
            results.append({"seed": seed, "status": "skipped", "reason": str(exc)})
            continue

        common_attack = sorted(set(left.attack) & set(right.attack))
        common_defence = sorted(set(left.defence) & set(right.defence))
        if len(common_attack) < 4 or len(common_defence) < 4:
            results.append({
                "seed": seed,
                "status": "skipped",
                "reason": "fewer than four shared teams across split fits",
            })
            continue
        results.append({
            "seed": seed,
            "status": "fitted",
            "left_training_rows": left.training_rows,
            "right_training_rows": right.training_rows,
            "shared_attack_teams": len(common_attack),
            "shared_defence_teams": len(common_defence),
            "attack_rank_correlation_between_halves": _correlation(left.attack, right.attack),
            "defence_rank_correlation_between_halves": _correlation(left.defence, right.defence),
            "attack_log_effect_mae_between_halves": statistics.mean(
                abs(left.attack[team] - right.attack[team]) for team in common_attack
            ),
            "defence_log_effect_mae_between_halves": statistics.mean(
                abs(left.defence[team] - right.defence[team]) for team in common_defence
            ),
            "chronology_used": False,
            "benchmark_eligible": False,
            "forecasting_authorized": False,
            "production_authorized": False,
        })
    return results


def analyze(
    records,
    *,
    source_release_sha256: str,
    canonical_snapshot_sha256: str,
    approved_training_licences: list[str],
    minimum_season_rows: int = 20,
    prior_strength_rows: float = 40.0,
    regularization: float = 0.05,
    split_sample_diagnostics: bool = False,
) -> dict:
    by_competition = defaultdict(list)
    for record in records:
        by_competition[record.competition_id].append(record)

    fitted = []
    pooled_competitions = []
    skipped = []
    started = time.perf_counter()
    for competition_id, competition_rows in sorted(
        by_competition.items(), key=lambda item: (-len(item[1]), item[0])
    ):
        try:
            model = fit_model_11_season_aware(
                records,
                source_release_sha256=source_release_sha256,
                canonical_snapshot_sha256=canonical_snapshot_sha256,
                competition_id=competition_id,
                approved_training_licences=approved_training_licences,
                minimum_season_rows=minimum_season_rows,
                prior_strength_rows=prior_strength_rows,
                regularization=regularization,
            )
        except (ValueError, PermissionError, RuntimeError, ArithmeticError) as exc:
            skipped.append({
                "competition_id": competition_id,
                "candidate_rows": len(competition_rows),
                "reason": str(exc),
            })
            continue

        pooled = model.pooled_model
        pooled_competitions.append(competition_id)
        for season, effects in sorted(model.season_effects.items()):
            common_attack = sorted(set(pooled.attack) & set(effects.attack))
            common_defence = sorted(set(pooled.defence) & set(effects.defence))
            season_rows = [
                row for row in competition_rows if row.season.strip() == season
            ]
            active_teams = {
                row.home_team.strip().casefold() for row in season_rows
            } | {
                row.away_team.strip().casefold() for row in season_rows
            }
            active_attack = sorted(set(pooled.attack) & set(effects.attack) & active_teams)
            active_defence = sorted(set(pooled.defence) & set(effects.defence) & active_teams)
            active_attack_correlation = _correlation(
                {team: pooled.attack[team] for team in active_attack},
                {team: effects.attack[team] for team in active_attack},
            )
            active_defence_correlation = _correlation(
                {team: pooled.defence[team] for team in active_defence},
                {team: effects.defence[team] for team in active_defence},
            )
            attack_deltas = sorted(
                ((team, effects.attack[team] - pooled.attack[team]) for team in common_attack),
                key=lambda item: abs(item[1]), reverse=True,
            )
            defence_deltas = sorted(
                ((team, effects.defence[team] - pooled.defence[team]) for team in common_defence),
                key=lambda item: abs(item[1]), reverse=True,
            )
            split_results = (
                _split_sample_stability(
                    season_rows,
                    source_release_sha256=source_release_sha256,
                    canonical_snapshot_sha256=canonical_snapshot_sha256,
                    approved_training_licences=approved_training_licences,
                    regularization=regularization,
                )
                if split_sample_diagnostics else []
            )
            fitted.append({
                "competition_id": competition_id,
                "season": season,
                "training_rows": effects.training_rows,
                "distinct_teams": effects.distinct_teams,
                "shrinkage_weight": effects.shrinkage_weight,
                "fallback_to_competition_baseline": effects.fallback_to_competition_baseline,
                "attack_rank_correlation_vs_pooled": _correlation(pooled.attack, effects.attack),
                "defence_rank_correlation_vs_pooled": _correlation(pooled.defence, effects.defence),
                "team_effect_delta_diagnostics": {
                    "shared_attack_teams": len(common_attack),
                    "shared_defence_teams": len(common_defence),
                    "active_teams": len(active_teams),
                    "active_team_attack_rank_correlation_vs_pooled": active_attack_correlation,
                    "active_team_defence_rank_correlation_vs_pooled": active_defence_correlation,
                    "mean_absolute_attack_log_effect_delta": (
                        statistics.mean(abs(delta) for _, delta in attack_deltas) if attack_deltas else None
                    ),
                    "mean_absolute_defence_log_effect_delta": (
                        statistics.mean(abs(delta) for _, delta in defence_deltas) if defence_deltas else None
                    ),
                    "largest_attack_log_effect_deltas": [
                        {"team_key": team, "delta": delta} for team, delta in attack_deltas[:5]
                    ],
                    "largest_defence_log_effect_deltas": [
                        {"team_key": team, "delta": delta} for team, delta in defence_deltas[:5]
                    ],
                },
                "source_model_fingerprint": effects.source_model_fingerprint,
                "split_sample_stability": split_results,
            })

    successful = [item for item in fitted if not item["fallback_to_competition_baseline"]]
    attack_correlations = [
        item["attack_rank_correlation_vs_pooled"] for item in successful
        if item["attack_rank_correlation_vs_pooled"] is not None
    ]
    defence_correlations = [
        item["defence_rank_correlation_vs_pooled"] for item in successful
        if item["defence_rank_correlation_vs_pooled"] is not None
    ]
    active_attack_correlations = [
        item["team_effect_delta_diagnostics"]["active_team_attack_rank_correlation_vs_pooled"]
        for item in successful
        if item["team_effect_delta_diagnostics"]["active_team_attack_rank_correlation_vs_pooled"] is not None
    ]
    active_defence_correlations = [
        item["team_effect_delta_diagnostics"]["active_team_defence_rank_correlation_vs_pooled"]
        for item in successful
        if item["team_effect_delta_diagnostics"]["active_team_defence_rank_correlation_vs_pooled"] is not None
    ]
    split_comparisons = [
        item for group in fitted for item in group.get("split_sample_stability", [])
        if item.get("status") == "fitted"
    ]
    split_attack_correlations = [
        item["attack_rank_correlation_between_halves"] for item in split_comparisons
        if item["attack_rank_correlation_between_halves"] is not None
    ]
    split_defence_correlations = [
        item["defence_rank_correlation_between_halves"] for item in split_comparisons
        if item["defence_rank_correlation_between_halves"] is not None
    ]
    split_attempts = [item for group in fitted for item in group.get("split_sample_stability", [])]
    return {
        "analysis_schema": "model-11-wfd-season-aware-analysis-v4",
        "model": "MODEL-11 experimental season-aware Poisson team effects",
        "created_at_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "source": {
            "dataset": "World Football Database v1.0.0",
            "doi": "10.5281/zenodo.24420784",
            "attribution": "Matt Crawford, World Football Database",
            "declared_dataset_license": "CC BY 4.0",
            "source_release_sha256": source_release_sha256,
            "canonical_snapshot_sha256": canonical_snapshot_sha256,
            "canonical_snapshot_rows": len(records),
            "approved_row_level_training_licences": sorted(approved_training_licences),
        },
        "method": {
            "training_mode": "unordered_historical_snapshot",
            "season_labels_are_categorical": True,
            "season_labels_sorted_or_interpreted_as_chronology": False,
            "regularization": regularization,
            "minimum_season_rows": minimum_season_rows,
            "prior_strength_rows": prior_strength_rows,
            "shrinkage": "n / (n + prior_strength_rows)",
            "rank_correlation_reference": "shrunk season effects compared with pooled competition effects",
        },
        "summary": {
            "competitions_with_pooled_fit": len(pooled_competitions),
            "competitions_skipped": len(skipped),
            "season_groups_seen": len(fitted),
            "season_groups_fitted": len(successful),
            "season_groups_using_pooled_fallback": len(fitted) - len(successful),
            "season_training_rows": sum(item["training_rows"] for item in fitted),
            "season_rows_with_fit": sum(item["training_rows"] for item in successful),
            "season_group_rows": _quantiles([float(item["training_rows"]) for item in fitted]),
            "shrinkage_weight": _quantiles([float(item["shrinkage_weight"]) for item in successful]),
            "attack_rank_correlation_vs_pooled": _quantiles(attack_correlations),
            "defence_rank_correlation_vs_pooled": _quantiles(defence_correlations),
            "active_team_attack_rank_correlation_vs_pooled": _quantiles(active_attack_correlations),
            "active_team_defence_rank_correlation_vs_pooled": _quantiles(active_defence_correlations),
            "active_team_rank_correlation_scope": "teams appearing in the season's match rows and shared by pooled and season effect maps",
            "split_sample_diagnostics_enabled": split_sample_diagnostics,
            "split_sample_seeds": [17, 37, 73] if split_sample_diagnostics else [],
            "split_sample_comparisons": len(split_comparisons),
            "split_sample_skipped": sum(item.get("status") == "skipped" for item in split_attempts),
            "split_sample_attack_rank_correlation_between_halves": _quantiles(split_attack_correlations),
            "split_sample_defence_rank_correlation_between_halves": _quantiles(split_defence_correlations),
            "elapsed_seconds": round(time.perf_counter() - started, 3),
        },
        "skipped_competitions": skipped,
        "season_groups": fitted,
        "scientific_status": {
            "strict_wfd_benchmark_eligible_records": 0,
            "result_publication_timestamps_established": False,
            "chronological_validation_performed": False,
            "predictive_accuracy_established": False,
            "forecasting_authorized": False,
            "production_authorized": False,
            "performance_claim_authorized": False,
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--source-archive", required=True, type=Path)
    parser.add_argument("--source-release-sha256", required=True)
    parser.add_argument("--expected-canonical-sha256", required=True)
    parser.add_argument("--approved-training-license", action="append", default=[])
    parser.add_argument("--minimum-season-rows", type=int, default=20)
    parser.add_argument("--prior-strength-rows", type=float, default=40.0)
    parser.add_argument("--regularization", type=float, default=0.05)
    parser.add_argument("--split-sample-diagnostics", action="store_true")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if not args.approved_training_license:
        parser.error("at least one --approved-training-license is required")

    source_sha = hashlib.sha256(args.source_archive.read_bytes()).hexdigest()
    if source_sha != args.source_release_sha256.lower():
        raise ValueError("source archive SHA-256 does not match the expected release digest")
    records, canonical_sha, licence_counts = load_snapshot(
        args.input, expected_sha256=args.expected_canonical_sha256
    )
    report = analyze(
        records,
        source_release_sha256=source_sha,
        canonical_snapshot_sha256=canonical_sha,
        approved_training_licences=args.approved_training_license,
        minimum_season_rows=args.minimum_season_rows,
        prior_strength_rows=args.prior_strength_rows,
        regularization=args.regularization,
        split_sample_diagnostics=args.split_sample_diagnostics,
    )
    report["source"]["row_level_licence_counts"] = licence_counts
    payload = json.dumps(report, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")
    report["report_sha256"] = hashlib.sha256(payload).hexdigest()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")
    print(json.dumps({
        "output": str(args.output),
        "report_sha256": report["report_sha256"],
        **report["summary"],
        "scientific_status": report["scientific_status"],
    }, indent=2))


if __name__ == "__main__":
    main()
