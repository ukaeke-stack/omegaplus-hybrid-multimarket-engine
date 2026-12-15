"""Join team-omission sensitivity with observed fixture exposure.

Associations are descriptive and do not establish causation, uncertainty, or
predictive validity. All inputs are checksum-pinned upstream artifacts.
"""
from __future__ import annotations

import argparse
import json
import math
from datetime import datetime, timezone
from pathlib import Path

from scipy.stats import pearsonr, spearmanr


def _correlation(x, y, method):
    if len(x) < 3 or len(set(x)) < 2 or len(set(y)) < 2:
        return {"coefficient": None, "p_value": None, "n": len(x),
                "status": "insufficient_variation_or_sample"}
    result = pearsonr(x, y) if method == "pearson" else spearmanr(x, y)
    coefficient, p_value = float(result.statistic), float(result.pvalue)
    if not math.isfinite(coefficient) or not math.isfinite(p_value):
        return {"coefficient": None, "p_value": None, "n": len(x),
                "status": "non_finite_result"}
    return {"coefficient": coefficient, "p_value": p_value, "n": len(x),
            "status": "descriptive_only"}


def build_report(influence, coverage):
    coverage_by_season = {
        (r["competition_id"], r["season"]): {
            t["team"].strip().casefold(): t for t in r.get("teams", [])
        } for r in coverage.get("season_results", [])
    }
    joined = []
    for season in influence.get("season_results", []):
        teams = coverage_by_season.get((season["competition_id"], season["season"]), {})
        for fit in season.get("regularization_results", []):
            if fit.get("status") != "fitted":
                continue
            for omission in fit.get("team_omissions", []):
                if omission.get("status") != "fitted":
                    continue
                exposure = teams.get(omission["omitted_team"].strip().casefold())
                if exposure is None:
                    continue
                joined.append({
                    "competition_id": season["competition_id"],
                    "season": season["season"],
                    "regularization": fit["regularization"],
                    "omitted_team": omission["omitted_team"],
                    "total_fixtures": exposure["total_fixtures"],
                    "home_fixtures": exposure["home_fixtures"],
                    "away_fixtures": exposure["away_fixtures"],
                    "home_away_count_gap": exposure["home_away_count_gap"],
                    "attack_log_effect_mae_vs_full": omission.get("attack_log_effect_mae_vs_full"),
                    "defence_log_effect_mae_vs_full": omission.get("defence_log_effect_mae_vs_full"),
                    "attack_rank_correlation_vs_full": omission.get("attack_rank_correlation_vs_full"),
                    "defence_rank_correlation_vs_full": omission.get("defence_rank_correlation_vs_full"),
                })
    associations = {}
    for reg in sorted({r["regularization"] for r in joined}):
        subset = [r for r in joined if r["regularization"] == reg]
        associations[str(reg)] = {}
        for metric in ("attack_log_effect_mae_vs_full", "defence_log_effect_mae_vs_full",
                       "attack_rank_correlation_vs_full", "defence_rank_correlation_vs_full"):
            valid = [r for r in subset if r[metric] is not None]
            x = [float(r["total_fixtures"]) for r in valid]
            y = [float(r[metric]) for r in valid]
            associations[str(reg)][metric] = {
                "pearson_vs_total_fixtures": _correlation(x, y, "pearson"),
                "spearman_vs_total_fixtures": _correlation(x, y, "spearman"),
            }
    return {
        "analysis_schema": "model-11-wfd-influence-coverage-association-v1",
        "created_at_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "source": {
            "influence_analysis_schema": influence.get("analysis_schema"),
            "fixture_coverage_analysis_schema": coverage.get("analysis_schema"),
        },
        "joined_omissions": joined,
        "joined_omission_count": len(joined),
        "associations_by_regularization": associations,
        "interpretation": (
            "Correlations describe association between observed team fixture exposure "
            "and leave-one-team-out parameter sensitivity in selected unordered snapshots. "
            "They are not causal effects, inferential evidence, temporal validation, or "
            "predictive accuracy. Omitted-team exposure is not an independent sample."
        ),
        "scientific_status": {
            "strict_wfd_benchmark_eligible_records": 0,
            "chronological_validation_performed": False,
            "predictive_accuracy_established": False,
            "forecasting_authorized": False,
            "production_authorized": False,
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--influence-report", required=True, type=Path)
    parser.add_argument("--coverage-report", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    influence = json.loads(args.influence_report.read_text(encoding="utf-8"))
    coverage = json.loads(args.coverage_report.read_text(encoding="utf-8"))
    report = build_report(influence, coverage)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\\n", encoding="utf-8")
    print(json.dumps({"output": str(args.output),
                      "joined_omission_count": report["joined_omission_count"]}, indent=2))


if __name__ == "__main__":
    main()
