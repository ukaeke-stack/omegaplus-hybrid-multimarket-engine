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
    """Return data-only Fisher information and its L2-penalized counterpart.

    The unpenalized design has two exact gauge invariances: shifting all
    attack and defence effects together, or shifting the intercept and all
    defence effects together, leaves every fitted rate unchanged.
    """
    teams = sorted(model.attack)
    index = {team: i for i, team in enumerate(teams)}
    size = 2 + 2 * len(teams)
    data = np.zeros((size, size), dtype=np.float64)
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
        data += rate_h * np.outer(xh, xh) + rate_a * np.outer(xa, xa)
    data /= len(rows)
    penalty = np.zeros_like(data)
    penalty[2:, 2:] = np.eye(2 * len(teams)) * model.regularization
    return data, data + penalty


def _spectrum_summary(matrix):
    values, vectors = np.linalg.eigh(matrix)
    maximum = float(values[-1])
    tolerance = max(1e-12, abs(maximum) * 1e-10)
    positive = values > tolerance
    positive_values = values[positive]
    minimum_positive = float(positive_values[0]) if len(positive_values) else None
    condition_positive = maximum / minimum_positive if minimum_positive else None
    return {
        "minimum_eigenvalue": float(values[0]),
        "maximum_eigenvalue": maximum,
        "numerical_rank": int(np.sum(positive)),
        "null_or_near_null_eigenvalue_count": int(np.sum(~positive)),
        "smallest_positive_eigenvalue": minimum_positive,
        "condition_number_on_positive_subspace": condition_positive,
        "eigenvalue_spectrum": [float(x) for x in values],
        "weakest_eigenvector": vectors[:, 0],
        "rank_tolerance": tolerance,
    }


def summarize_information(rows, model):
    data, penalized = information_matrix(rows, model)
    raw = _spectrum_summary(data)
    regularized = _spectrum_summary(penalized)
    teams = sorted(model.attack)
    # Two exact gauge directions exist in this parameterization:
    # (1) shift every attack and defence effect equally;
    # (2) shift the intercept and every defence effect equally.
    # The likelihood depends on intercept + attack - defence, so both
    # transformations leave every fitted rate unchanged.
    gauge = np.zeros((2 + 2 * len(teams), 2), dtype=np.float64)
    gauge[2:2 + len(teams), 0] = 1.0
    gauge[2 + len(teams):, 0] = 1.0
    gauge[0, 1] = 1.0
    gauge[2 + len(teams):, 1] = 1.0
    gauge, _ = np.linalg.qr(gauge)
    null_mask = raw["eigenvalue_spectrum"]
    null_vectors = np.linalg.eigh(data)[1][:, :raw["null_or_near_null_eigenvalue_count"]]
    gauge_alignment = float(np.linalg.norm(gauge.T @ null_vectors, ord="fro") ** 2 / 2.0)
    gauge_alignment = min(1.0, max(0.0, gauge_alignment))
    excess_nullity = max(0, raw["null_or_near_null_eigenvalue_count"] - gauge.shape[1])
    # For a useful weak direction, use the weakest positive-curvature eigenvector
    # of the unpenalized likelihood rather than a structural gauge-null vector.
    _, vectors = np.linalg.eigh(data)
    weak_index = raw["null_or_near_null_eigenvalue_count"]
    weakest_identified = vectors[:, weak_index] if weak_index < len(teams) * 2 + 2 else vectors[:, -1]
    attack_load = sorted(
        ((team, float(weakest_identified[2 + i])) for i, team in enumerate(teams)),
        key=lambda x: abs(x[1]), reverse=True,
    )[:5]
    defence_load = sorted(
        ((team, float(weakest_identified[2 + len(teams) + i])) for i, team in enumerate(teams)),
        key=lambda x: abs(x[1]), reverse=True,
    )[:5]
    return {
        "parameter_count": int(data.shape[0]),
        "unpenalized_likelihood_information": {
            key: value for key, value in raw.items() if key != "weakest_eigenvector"
        },
        "penalized_objective_information": {
            key: value for key, value in regularized.items() if key != "weakest_eigenvector"
        },
        "identified_subspace_weakest_direction": {
            "intercept_loading": float(weakest_identified[0]),
            "home_advantage_loading": float(weakest_identified[1]),
            "largest_attack_loadings": [{"team": t, "loading": v} for t, v in attack_load],
            "largest_defence_loadings": [{"team": t, "loading": v} for t, v in defence_load],
        },
        "gauge_symmetry": {
            "description": "two exact invariances: equal attack/defence shift, and equal intercept/defence shift",
            "null_direction_alignment_with_structural_gauge_subspace": gauge_alignment,
            "null_subspace_alignment_with_structural_gauge_subspace": gauge_alignment,
            "observed_unpenalized_nullity": raw["null_or_near_null_eigenvalue_count"],
            "excess_nullity_beyond_structural_gauges": excess_nullity,
            "structural_gauge_directions": 2,
            "expected_unpenalized_nullity": 2,
        },
        "regularization": {
            "lambda": float(model.regularization),
            "penalty_added_to_attack_and_defence_diagonal": True,
        },
        "interpretation": "Data-only curvature exposes structural non-identifiability; L2 makes the penalized matrix full rank but does not add information to the observations. Positive-subspace conditioning is a local numerical diagnostic, not parameter uncertainty or forecast validation.",
        "matrix_definition": "data: X_transpose_diag(fitted_poisson_rates)_X / match_count; penalized: data + lambda*I on attack/defence coordinates",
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
