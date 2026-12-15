"""MODEL-11 regularization and shrinkage sensitivity on weakest league seasons.

Unordered historical-snapshot diagnostics only. No chronology or forecast authority.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import importlib.util
import json
import math
from pathlib import Path
import statistics

from scipy.stats import spearmanr

from omegaplus_engine.models.model_11_snapshot_training import fit_model_11_unordered_historical_snapshot
from omegaplus_engine.models.model_11_season_aware import fit_model_11_season_aware

ROOT = Path(__file__).resolve().parents[1]


def _load_script(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / filename)
    module = importlib.util.module_from_spec(spec)
    assert spec is not None and spec.loader is not None
    spec.loader.exec_module(module)
    return module


_BASE = _load_script("model11_season_aware_sensitivity_base", "analyze_model_11_wfd_season_aware.py")
_STRAT = _load_script("model11_stratified_sensitivity_base", "analyze_model_11_wfd_stratified_split.py")


def _corr(left: dict[str, float], right: dict[str, float]) -> float | None:
    common = sorted(set(left) & set(right))
    if len(common) < 4:
        return None
    value = float(spearmanr([left[k] for k in common], [right[k] for k in common]).statistic)
    return value if math.isfinite(value) else None


def _median(values):
    values = [float(x) for x in values if x is not None and math.isfinite(float(x))]
    return statistics.median(values) if values else None


def _league_like(competition_id: str) -> bool:
    key = competition_id.casefold()
    return any(token in key for token in (
        "league", "bundesliga", "serie", "divisi", "national-league",
        "segunda", "liga", "premier",
    )) and not any(token in key for token in ("cup", "world-cup", "euro", "champions", "conference", "europa"))


def run_sensitivity(
    records, baseline_report: dict, *, source_release_sha256: str,
    canonical_snapshot_sha256: str, approved_licences: list[str],
    regularization_grid=(0.01, 0.025, 0.05, 0.1, 0.2, 0.5),
    prior_strength_grid=(20.0, 40.0, 80.0), target_count=12,
    seeds=(17, 37, 73),
):
    groups = baseline_report.get("season_groups", [])
    ranked = []
    for group in groups:
        if not _league_like(group["competition_id"]):
            continue
        splits = [x for x in group.get("split_sample_stability", []) if x.get("status") == "fitted"]
        correlations = [
            x[key] for x in splits
            for key in ("attack_rank_correlation_between_halves", "defence_rank_correlation_between_halves")
            if x.get(key) is not None and math.isfinite(x[key])
        ]
        if not correlations:
            continue
        ranked.append((_median(correlations), group["competition_id"], group["season"], group))
    ranked.sort(key=lambda x: (x[0], x[1], x[2]))
    targets = [x[3] for x in ranked[:target_count]]
    by_comp = {}
    for row in records:
        if row.upstream_licence.strip().casefold() in {x.casefold() for x in approved_licences}:
            by_comp.setdefault(row.competition_id, []).append(row)

    output = []
    pooled_cache = {}
    seasonal_cache = {}
    split_cache = {}
    for group in targets:
        comp, season = group["competition_id"], group["season"]
        competition_rows = by_comp.get(comp, [])
        season_rows = [r for r in competition_rows if r.season.strip() == season]
        if not season_rows:
            output.append({"competition_id": comp, "season": season, "status": "skipped", "reason": "no approved rows"})
            continue
        for reg in regularization_grid:
            key = (comp, float(reg))
            if key not in pooled_cache:
                pooled_cache[key] = fit_model_11_unordered_historical_snapshot(
                    competition_rows, source_release_sha256=source_release_sha256,
                    canonical_snapshot_sha256=canonical_snapshot_sha256,
                    competition_id=comp, approved_training_licences=approved_licences,
                    regularization=float(reg), minimum_rows=20,
                )
            if (comp, season, float(reg)) not in seasonal_cache:
                seasonal_cache[(comp, season, float(reg))] = fit_model_11_unordered_historical_snapshot(
                    season_rows, source_release_sha256=source_release_sha256,
                    canonical_snapshot_sha256=canonical_snapshot_sha256,
                    competition_id=comp, approved_training_licences=approved_licences,
                    regularization=float(reg), minimum_rows=20,
                )

        baseline_pooled = pooled_cache[(comp, 0.05)]
        baseline_seasonal = seasonal_cache[(comp, season, 0.05)]
        baseline_weight = len(season_rows) / (len(season_rows) + 40.0)
        baseline_attack = dict(baseline_pooled.attack)
        baseline_defence = dict(baseline_pooled.defence)
        for team in set(baseline_attack) & set(baseline_seasonal.attack):
            baseline_attack[team] = baseline_weight * baseline_seasonal.attack[team] + (1 - baseline_weight) * baseline_pooled.attack[team]
            baseline_defence[team] = baseline_weight * baseline_seasonal.defence[team] + (1 - baseline_weight) * baseline_pooled.defence[team]

        parameter_rows = []
        for reg in regularization_grid:
            pooled = pooled_cache[(comp, float(reg))]
            seasonal = seasonal_cache[(comp, season, float(reg))]
            for prior in prior_strength_grid:
                weight = len(season_rows) / (len(season_rows) + float(prior))
                attack = dict(pooled.attack)
                defence = dict(pooled.defence)
                for team in set(attack) & set(seasonal.attack):
                    attack[team] = weight * seasonal.attack[team] + (1 - weight) * pooled.attack[team]
                    defence[team] = weight * seasonal.defence[team] + (1 - weight) * pooled.defence[team]
                common_a = set(attack) & set(baseline_attack)
                common_d = set(defence) & set(baseline_defence)
                parameter_rows.append({
                    "regularization": float(reg), "prior_strength_rows": float(prior),
                    "shrinkage_weight": weight,
                    "attack_rank_correlation_vs_baseline": _corr(attack, baseline_attack),
                    "defence_rank_correlation_vs_baseline": _corr(defence, baseline_defence),
                    "attack_log_effect_mae_vs_baseline": statistics.mean(abs(attack[t] - baseline_attack[t]) for t in common_a) if common_a else None,
                    "defence_log_effect_mae_vs_baseline": statistics.mean(abs(defence[t] - baseline_defence[t]) for t in common_d) if common_d else None,
                    "mean_absolute_attack_effect": statistics.mean(abs(v) for v in attack.values()),
                    "mean_absolute_defence_effect": statistics.mean(abs(v) for v in defence.values()),
                    "pooled_optimizer_converged": pooled.converged,
                    "season_optimizer_converged": seasonal.converged,
                })

            split_key = (comp, season, float(reg))
            if split_key not in split_cache:
                split_metrics = []
                for seed in seeds:
                    halves, _coverage = _STRAT._stratified_halves(season_rows, seed)
                    try:
                        left, right = [
                            fit_model_11_unordered_historical_snapshot(
                                half, source_release_sha256=source_release_sha256,
                                canonical_snapshot_sha256=canonical_snapshot_sha256,
                                competition_id=comp, approved_training_licences=approved_licences,
                                regularization=float(reg), minimum_rows=20,
                            ) for half in halves
                        ]
                    except (ValueError, PermissionError, RuntimeError, ArithmeticError) as exc:
                        split_metrics.append({"seed": seed, "status": "skipped", "reason": str(exc)})
                        continue
                    common_attack = set(left.attack) & set(right.attack)
                    common_defence = set(left.defence) & set(right.defence)
                    split_metrics.append({
                        "seed": seed, "status": "fitted",
                        "attack_rank_correlation": _corr(left.attack, right.attack),
                        "defence_rank_correlation": _corr(left.defence, right.defence),
                        "attack_log_effect_mae": statistics.mean(abs(left.attack[t] - right.attack[t]) for t in common_attack) if common_attack else None,
                        "defence_log_effect_mae": statistics.mean(abs(left.defence[t] - right.defence[t]) for t in common_defence) if common_defence else None,
                        "left_rows": left.training_rows, "right_rows": right.training_rows,
                    })
                split_cache[split_key] = split_metrics

        split_summaries = []
        for reg in regularization_grid:
            rows = split_cache[(comp, season, float(reg))]
            fitted = [x for x in rows if x["status"] == "fitted"]
            split_summaries.append({
                "regularization": float(reg),
                "fitted_seeds": len(fitted), "skipped_seeds": len(rows) - len(fitted),
                "median_attack_rank_correlation": _median([x.get("attack_rank_correlation") for x in fitted]),
                "median_defence_rank_correlation": _median([x.get("defence_rank_correlation") for x in fitted]),
                "median_attack_log_effect_mae": _median([x.get("attack_log_effect_mae") for x in fitted]),
                "median_defence_log_effect_mae": _median([x.get("defence_log_effect_mae") for x in fitted]),
                "seed_results": rows,
            })
        output.append({
            "competition_id": comp, "season": season,
            "baseline_split_rank_correlation": ranked[[x[3] for x in ranked].index(group)][0],
            "training_rows": len(season_rows),
            "distinct_teams": len({r.home_team.casefold() for r in season_rows} | {r.away_team.casefold() for r in season_rows}),
            "parameter_sensitivity": parameter_rows,
            "split_stability_by_regularization": split_summaries,
        })

    return {
        "analysis_schema": "model-11-wfd-regularization-sensitivity-v1",
        "created_at_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "source": baseline_report.get("source", {}),
        "selection": {
            "rule": "lowest baseline median attack/defence split-rank correlation among league-like competition IDs; cup and international tournament IDs excluded",
            "target_count": target_count,
            "selected_groups": [{"competition_id": x["competition_id"], "season": x["season"]} for x in targets],
        },
        "grids": {"regularization": list(regularization_grid), "prior_strength_rows": list(prior_strength_grid), "split_seeds": list(seeds)},
        "season_results": output,
        "scientific_status": {
            "strict_wfd_benchmark_eligible_records": 0,
            "chronology_used": False, "chronological_validation_performed": False,
            "predictive_accuracy_established": False, "forecasting_authorized": False,
            "production_authorized": False,
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--baseline-report", required=True, type=Path)
    parser.add_argument("--source-release-sha256", required=True)
    parser.add_argument("--expected-canonical-sha256", required=True)
    parser.add_argument("--approved-training-license", action="append", default=[])
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--target-count", type=int, default=12)
    args = parser.parse_args()
    records, digest, _licences = _BASE.load_snapshot(args.input, expected_sha256=args.expected_canonical_sha256)
    baseline = json.loads(args.baseline_report.read_text(encoding="utf-8"))
    result = run_sensitivity(
        records, baseline, source_release_sha256=args.source_release_sha256,
        canonical_snapshot_sha256=digest, approved_licences=args.approved_training_license,
        target_count=args.target_count,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"output": str(args.output), "selected_groups": result["selection"]["selected_groups"], "season_count": len(result["season_results"])}, indent=2))


if __name__ == "__main__":
    main()
