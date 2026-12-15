"""Leave-one-team-out influence diagnostics for MODEL-11 WFD snapshot research.

CI execution is wired through the parent analysis branch.

This measures sensitivity of unordered historical-snapshot parameters to removing
all fixtures involving one team. It is not causal analysis or forecast validation.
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

ROOT = Path(__file__).resolve().parents[1]
_SPEC = importlib.util.spec_from_file_location(
    "model11_influence_base", ROOT / "scripts" / "analyze_model_11_wfd_season_aware.py"
)
_BASE = importlib.util.module_from_spec(_SPEC)
assert _SPEC is not None and _SPEC.loader is not None
_SPEC.loader.exec_module(_BASE)


def _league_like(competition_id):
    key = competition_id.casefold()
    return any(token in key for token in (
        "league", "bundesliga", "serie", "divisi", "national-league",
        "segunda", "liga", "premier",
    )) and not any(token in key for token in (
        "cup", "world-cup", "euro", "champions", "conference", "europa"
    ))


def _teams(rows):
    return sorted({r.home_team.strip().casefold() for r in rows} |
                  {r.away_team.strip().casefold() for r in rows})


def _without_team(rows, team):
    key = team.strip().casefold()
    return [r for r in rows if r.home_team.strip().casefold() != key
            and r.away_team.strip().casefold() != key]


def _correlation(left, right):
    common = sorted(set(left) & set(right))
    if len(common) < 4:
        return None
    value = float(spearmanr([left[t] for t in common], [right[t] for t in common]).statistic)
    return value if math.isfinite(value) else None


def _mae(left, right):
    common = set(left) & set(right)
    return statistics.mean(abs(left[t] - right[t]) for t in common) if common else None


def run_influence_analysis(records, baseline_report, *, source_release_sha256,
                           canonical_snapshot_sha256, approved_licences,
                           target_count=12, regularizations=(0.05, 0.2)):
    approved = {x.casefold() for x in approved_licences}
    groups = []
    for group in baseline_report.get("season_groups", []):
        fitted = [x for x in group.get("split_sample_stability", []) if x.get("status") == "fitted"]
        vals = [x[k] for x in fitted for k in (
            "attack_rank_correlation_between_halves", "defence_rank_correlation_between_halves"
        ) if x.get(k) is not None and math.isfinite(x[k])]
        if vals and _league_like(group["competition_id"]):
            groups.append((statistics.median(vals), group["competition_id"], group["season"]))
    groups.sort(key=lambda x: (x[0], x[1], x[2]))
    selected = groups[:target_count]
    by_comp = {}
    for row in records:
        if row.upstream_licence.strip().casefold() in approved:
            by_comp.setdefault(row.competition_id, []).append(row)

    results = []
    for baseline_score, comp, season in selected:
        rows = [r for r in by_comp.get(comp, []) if r.season.strip() == season]
        team_names = _teams(rows)
        season_result = {"competition_id": comp, "season": season,
                         "baseline_split_rank_correlation": baseline_score,
                         "training_rows": len(rows), "team_count": len(team_names),
                         "regularization_results": []}
        for reg in regularizations:
            entry = {"regularization": float(reg), "status": "skipped",
                     "team_omissions": [], "failure_count": 0}
            try:
                full = fit_model_11_unordered_historical_snapshot(
                    rows, source_release_sha256=source_release_sha256,
                    canonical_snapshot_sha256=canonical_snapshot_sha256,
                    competition_id=comp, approved_training_licences=approved_licences,
                    regularization=float(reg), minimum_rows=20,
                )
                entry["full_fit"] = {"converged": full.converged,
                                     "training_rows": full.training_rows,
                                     "team_count": len(full.attack)}
            except (ValueError, PermissionError, RuntimeError, ArithmeticError) as exc:
                entry["reason"] = f"full fit failed: {exc}"
                season_result["regularization_results"].append(entry)
                continue

            for omitted in team_names:
                remaining_rows = _without_team(rows, omitted)
                item = {"omitted_team": omitted, "removed_fixture_rows": len(rows) - len(remaining_rows),
                        "remaining_fixture_rows": len(remaining_rows)}
                if len(remaining_rows) < 20:
                    item.update(status="skipped", reason="fewer than 20 remaining fixtures")
                    entry["team_omissions"].append(item)
                    continue
                try:
                    reduced = fit_model_11_unordered_historical_snapshot(
                        remaining_rows, source_release_sha256=source_release_sha256,
                        canonical_snapshot_sha256=canonical_snapshot_sha256,
                        competition_id=comp, approved_training_licences=approved_licences,
                        regularization=float(reg), minimum_rows=20,
                    )
                    item.update({
                        "status": "fitted", "optimizer_converged": reduced.converged,
                        "remaining_team_count": len(reduced.attack),
                        "shared_attack_team_count": len(set(full.attack) & set(reduced.attack)),
                        "shared_defence_team_count": len(set(full.defence) & set(reduced.defence)),
                        "attack_rank_correlation_vs_full": _correlation(full.attack, reduced.attack),
                        "defence_rank_correlation_vs_full": _correlation(full.defence, reduced.defence),
                        "attack_log_effect_mae_vs_full": _mae(full.attack, reduced.attack),
                        "defence_log_effect_mae_vs_full": _mae(full.defence, reduced.defence),
                    })
                except (ValueError, PermissionError, RuntimeError, ArithmeticError) as exc:
                    item.update(status="failed", reason=str(exc))
                    entry["failure_count"] += 1
                entry["team_omissions"].append(item)

            fitted = [x for x in entry["team_omissions"] if x["status"] == "fitted"]
            for metric in ("attack_log_effect_mae_vs_full", "defence_log_effect_mae_vs_full"):
                candidates = [x for x in fitted if x.get(metric) is not None]
                entry["most_influential_" + metric.split("_log")[0] + "_team"] = (
                    max(candidates, key=lambda x: x[metric])["omitted_team"] if candidates else None
                )
            entry["median_attack_rank_correlation"] = (
                statistics.median(x["attack_rank_correlation_vs_full"] for x in fitted
                                  if x.get("attack_rank_correlation_vs_full") is not None)
                if any(x.get("attack_rank_correlation_vs_full") is not None for x in fitted) else None
            )
            entry["median_defence_rank_correlation"] = (
                statistics.median(x["defence_rank_correlation_vs_full"] for x in fitted
                                  if x.get("defence_rank_correlation_vs_full") is not None)
                if any(x.get("defence_rank_correlation_vs_full") is not None for x in fitted) else None
            )
            entry["status"] = "fitted"
            season_result["regularization_results"].append(entry)
        results.append(season_result)

    return {
        "analysis_schema": "model-11-wfd-team-influence-v1",
        "created_at_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "source": baseline_report.get("source", {}),
        "selection": {"rule": "lowest baseline median split-half attack/defence rank correlations among league competitions",
                      "target_count": target_count,
                      "selected_groups": [{"competition_id": c, "season": s} for _, c, s in selected]},
        "method": {"unit_of_omission": "all season fixtures involving one team",
                   "comparison": "remaining teams' fitted attack/defence effects against the full-season fit",
                   "interpretation": "descriptive parameter sensitivity; not causal influence"},
        "season_results": results,
        "scientific_status": {"strict_wfd_benchmark_eligible_records": 0,
                              "chronology_used": False, "chronological_validation_performed": False,
                              "predictive_accuracy_established": False, "forecasting_authorized": False,
                              "production_authorized": False},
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
    records, digest, _ = _BASE.load_snapshot(args.input, expected_sha256=args.expected_canonical_sha256)
    baseline = json.loads(args.baseline_report.read_text(encoding="utf-8"))
    report = run_influence_analysis(records, baseline,
        source_release_sha256=args.source_release_sha256,
        canonical_snapshot_sha256=digest,
        approved_licences=args.approved_training_license, target_count=args.target_count)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"output": str(args.output), "selected_groups": report["selection"]["selected_groups"],
                      "season_count": len(report["season_results"])}, indent=2))


if __name__ == "__main__":
    main()
