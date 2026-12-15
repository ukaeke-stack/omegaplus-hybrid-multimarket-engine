"""MODEL-11 penalized information-matrix diagnostics on unordered WFD snapshots.

Reports local curvature and weak parameter directions at the fitted optimum.
This is a descriptive numerical diagnostic, not a temporal or predictive test.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import importlib.util
import json
import math
from pathlib import Path
import statistics

import numpy as np

from omegaplus_engine.models.model_11_snapshot_training import fit_model_11_unordered_historical_snapshot
from omegaplus_engine.models.attack_defence_expected_goals import _key

ROOT = Path(__file__).resolve().parents[1]
_SPEC = importlib.util.spec_from_file_location(
    "model11_information_base", ROOT / "scripts" / "analyze_model_11_wfd_season_aware.py"
)
_BASE = importlib.util.module_from_spec(_SPEC)
assert _SPEC is not None and _SPEC.loader is not None
_SPEC.loader.exec_module(_BASE)


def information_matrix(rows, model):
    """Observed penalized Poisson Hessian divided by match count."""
    teams = sorted(model.attack)
    index = {team: i for i, team in enumerate(teams)}
    size = 2 + 2 * len(teams)
    hessian = np.zeros((size, size), dtype=np.float64)
    for row in rows:
        home, away = index[_key(row.home_team)], index[_key(row.away_team)]
        eta_h = model.intercept + model.home_advantage + model.attack[teams[home]] - model.defence[teams[away]]
        eta_a = model.intercept + model.attack[teams[away]] - model.defence[teams[home]]
        rate_h, rate_a = math.exp(eta_h), math.exp(eta_a)
        xh = np.zeros(size); xa = np.zeros(size)
        xh[0] = 1.0; xh[1] = 1.0
        xh[2 + home] = 1.0; xh[2 + len(teams) + away] = -1.0
        xa[0] = 1.0
        xa[2 + away] = 1.0; xa[2 + len(teams) + home] = -1.0
        hessian += rate_h * np.outer(xh, xh) + rate_a * np.outer(xa, xa)
    hessian /= len(rows)
    hessian[2:, 2:] += np.eye(2 * len(teams)) * model.regularization
    return hessian


def summarize_information(rows, model):
    hessian = information_matrix(rows, model)
    eigenvalues = np.linalg.eigvalsh(hessian)
    positive = eigenvalues[eigenvalues > 0]
    min_eigen = float(eigenvalues[0])
    max_eigen = float(eigenvalues[-1])
    condition = max_eigen / min_eigen if min_eigen > 0 else None
    # Eigenvector of the least-curved direction, normalized to unit length.
    _, vectors = np.linalg.eigh(hessian)
    weakest = vectors[:, 0]
    teams = sorted(model.attack)
    attack_load = sorted(
        ((team, float(weakest[2 + i])) for i, team in enumerate(teams)),
        key=lambda x: abs(x[1]), reverse=True,
    )[:5]
    defence_load = sorted(
        ((team, float(weakest[2 + len(teams) + i])) for i, team in enumerate(teams)),
        key=lambda x: abs(x[1]), reverse=True,
    )[:5]
    return {
        "parameter_count": int(hessian.shape[0]),
        "minimum_eigenvalue": min_eigen,
        "maximum_eigenvalue": max_eigen,
        "condition_number": condition,
        "positive_eigenvalue_count": int(len(positive)),
        "near_flat_eigenvalue_count_below_1e-6": int(np.sum(eigenvalues < 1e-6)),
        "eigenvalue_spectrum": [float(x) for x in eigenvalues],
        "weakest_direction": {
            "intercept_loading": float(weakest[0]),
            "home_advantage_loading": float(weakest[1]),
            "largest_attack_loadings": [{"team": t, "loading": v} for t, v in attack_load],
            "largest_defence_loadings": [{"team": t, "loading": v} for t, v in defence_load],
        },
        "matrix_definition": "X_transpose_diag(fitted_poisson_rates)_X / match_count + L2_penalty_diagonal",
        "interpretation": "local curvature of the penalized objective; not parameter uncertainty intervals",
    }


def run_analysis(records, baseline, *, source_release_sha256, canonical_snapshot_sha256,
                 approved_licences, target_count=12, regularizations=(0.05, 0.2)):
    approved = {x.casefold() for x in approved_licences}
    ranked = []
    for group in baseline.get("season_groups", []):
        values = [v for item in group.get("split_sample_stability", []) if item.get("status") == "fitted"
                  for key in ("attack_rank_correlation_between_halves", "defence_rank_correlation_between_halves")
                  if (v := item.get(key)) is not None and math.isfinite(v)]
        cid = group["competition_id"].casefold()
        league = any(token in cid for token in ("league", "bundesliga", "serie", "divisi", "liga", "premier", "segunda"))
        excluded = any(token in cid for token in ("cup", "world-cup", "champions", "europa", "conference"))
        if values and league and not excluded:
            ranked.append((statistics.median(values), group["competition_id"], group["season"]))
    ranked.sort()
    by_comp = {}
    for row in records:
        if row.upstream_licence.strip().casefold() in approved:
            by_comp.setdefault(row.competition_id, []).append(row)
    seasons = []
    for split_score, competition, season in ranked[:target_count]:
        rows = [r for r in by_comp.get(competition, []) if r.season.strip() == season]
        season_out = {"competition_id": competition, "season": season,
                      "baseline_split_rank_correlation": split_score,
                      "fixture_rows": len(rows), "regularization_results": []}
        for reg in regularizations:
            item = {"regularization": reg, "status": "skipped"}
            try:
                model = fit_model_11_unordered_historical_snapshot(
                    rows, source_release_sha256=source_release_sha256,
                    canonical_snapshot_sha256=canonical_snapshot_sha256,
                    competition_id=competition, approved_training_licences=approved_licences,
                    regularization=reg, minimum_rows=20,
                )
                item.update({"status": "fitted", "optimizer_converged": model.converged,
                             "training_rows": model.training_rows, "team_count": len(model.attack),
                             **summarize_information(rows, model)})
            except (ValueError, PermissionError, RuntimeError, ArithmeticError) as exc:
                item["reason"] = str(exc)
            season_out["regularization_results"].append(item)
        seasons.append(season_out)
    return {
        "analysis_schema": "model-11-wfd-information-matrix-v1",
        "created_at_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "source": baseline.get("source", {}),
        "selection": {"rule": "weakest baseline split-half attack/defence rank correlations among league-like competitions",
                      "target_count": target_count,
                      "selected_groups": [{"competition_id": c, "season": s} for _, c, s in ranked[:target_count]]},
        "season_results": seasons,
        "scientific_status": {"strict_wfd_benchmark_eligible_records": 0,
                              "chronological_validation_performed": False,
                              "predictive_accuracy_established": False,
                              "forecasting_authorized": False, "production_authorized": False},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--baseline-report", required=True, type=Path)
    parser.add_argument("--source-release-sha256", required=True)
    parser.add_argument("--expected-canonical-sha256", required=True)
    parser.add_argument("--approved-training-license", action="append", default=[])
    parser.add_argument("--target-count", type=int, default=12)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    records, digest, _ = _BASE.load_snapshot(args.input, expected_sha256=args.expected_canonical_sha256)
    baseline = json.loads(args.baseline_report.read_text(encoding="utf-8"))
    report = run_analysis(records, baseline, source_release_sha256=args.source_release_sha256,
                          canonical_snapshot_sha256=digest,
                          approved_licences=args.approved_training_license, target_count=args.target_count)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"output": str(args.output), "season_count": len(report["season_results"])}, indent=2))


if __name__ == "__main__":
    main()
