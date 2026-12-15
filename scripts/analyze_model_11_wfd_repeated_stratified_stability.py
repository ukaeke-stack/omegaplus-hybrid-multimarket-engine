"""Repeated team/home-away-stratified split-sample stability diagnostics.

The split-half distributions quantify sensitivity to fixture allocation. They are
not confidence intervals, chronological validation, or forecast performance.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
import math
from pathlib import Path
import random
import statistics

import numpy as np
from scipy.linalg import subspace_angles

from omegaplus_engine.models.model_11_snapshot_training import fit_model_11_unordered_historical_snapshot

ROOT = Path(__file__).resolve().parents[1]
_BASE_SPEC = importlib.util.spec_from_file_location(
    "model11_repeated_split_base", ROOT / "scripts" / "analyze_model_11_wfd_season_aware.py"
)
_BASE = importlib.util.module_from_spec(_BASE_SPEC)
assert _BASE_SPEC is not None and _BASE_SPEC.loader is not None
_BASE_SPEC.loader.exec_module(_BASE)
_INFO_SPEC = importlib.util.spec_from_file_location(
    "model11_repeated_split_information", ROOT / "scripts" / "analyze_model_11_wfd_information_matrix.py"
)
_INFO = importlib.util.module_from_spec(_INFO_SPEC)
assert _INFO_SPEC is not None and _INFO_SPEC.loader is not None
_INFO_SPEC.loader.exec_module(_INFO)


def _team_role_counts(rows):
    counts = defaultdict(lambda: [0, 0])
    for row in rows:
        counts[row.home_team.strip().casefold()][0] += 1
        counts[row.away_team.strip().casefold()][1] += 1
    return counts


def _split_objective(rows, left, right):
    """Lower is better; balance each team's home and away exposure separately."""
    full = _team_role_counts(rows)
    a, b = _team_role_counts(left), _team_role_counts(right)
    total = len(rows)
    score = abs(len(left) - total / 2) / max(1.0, total / 2)
    for team, (home_total, away_total) in full.items():
        for role, target in ((0, home_total / 2), (1, away_total / 2)):
            scale = max(1.0, target)
            score += ((a[team][role] - target) / scale) ** 2
            score += ((b[team][role] - target) / scale) ** 2
            if target >= 1 and (a[team][role] == 0 or b[team][role] == 0):
                score += 25.0
    return score


def stratified_fixture_split(rows, *, seed: int, restarts: int = 24):
    """Deterministic greedy split balancing home and away counts per team."""
    if len(rows) < 2:
        raise ValueError("at least two fixtures are required")
    rng = random.Random(seed)
    totals = _team_role_counts(rows)
    rarity = {}
    for i, row in enumerate(rows):
        home = row.home_team.strip().casefold()
        away = row.away_team.strip().casefold()
        rarity[i] = 1.0 / max(1, totals[home][0]) + 1.0 / max(1, totals[away][1])
    best = None
    best_score = math.inf
    for _ in range(max(1, restarts)):
        tie = {i: rng.random() for i in range(len(rows))}
        order = sorted(range(len(rows)), key=lambda i: (-rarity[i], tie[i]))
        counts_left = defaultdict(lambda: [0, 0])
        counts_right = defaultdict(lambda: [0, 0])
        left, right = [], []
        for index in order:
            row = rows[index]
            home = row.home_team.strip().casefold()
            away = row.away_team.strip().casefold()
            home_target = max(1.0, totals[home][0] / 2.0)
            away_target = max(1.0, totals[away][1] / 2.0)
            left_score = (
                ((counts_left[home][0] + 1 - counts_right[home][0]) / home_target) ** 2
                + ((counts_left[away][1] + 1 - counts_right[away][1]) / away_target) ** 2
                + ((len(left) + 1 - len(right)) / max(1.0, len(rows) / 2.0)) ** 2
            )
            right_score = (
                ((counts_left[home][0] - counts_right[home][0] - 1) / home_target) ** 2
                + ((counts_left[away][1] - counts_right[away][1] - 1) / away_target) ** 2
                + ((len(left) - len(right) - 1) / max(1.0, len(rows) / 2.0)) ** 2
            )
            if left_score < right_score or (left_score == right_score and rng.random() < 0.5):
                left.append(row)
                counts_left[home][0] += 1
                counts_left[away][1] += 1
            else:
                right.append(row)
                counts_right[home][0] += 1
                counts_right[away][1] += 1
        score = _split_objective(rows, left, right)
        if score < best_score:
            best, best_score = (left[:], right[:]), score
    if not best or not best[0] or not best[1]:
        raise ValueError("stratified split produced an empty half")
    return best[0], best[1], float(best_score)



def stratified_block_split(rows, *, seed: int, restarts: int = 24):
    """Split whole rounds or dates to reduce within-block leakage.

    Round labels are preferred when at least two distinct labels cover >=80%
    of rows; otherwise dates are used under the same coverage rule. Fixture
    splitting is an explicit fallback when neither block key is populated.
    """
    if len(rows) < 2:
        raise ValueError("at least two fixtures are required")
    round_keys = [str(getattr(row, "round", "") or "").strip() for row in rows]
    date_keys = [row.match_date.isoformat() if getattr(row, "match_date", None) else "" for row in rows]
    block_unit, keys = "fixture", [str(row.match_id) for row in rows]
    for candidate, candidate_keys in (("competition_round", round_keys), ("match_date", date_keys)):
        present = [key for key in candidate_keys if key]
        if len(present) / len(rows) >= 0.80 and len(set(present)) >= 2:
            block_unit, keys = candidate, candidate_keys
            break
    grouped = defaultdict(list)
    for row, key in zip(rows, keys):
        grouped[key or f"__missing_{row.match_id}"].append(row)
    blocks = list(grouped.values())
    if len(blocks) < 2:
        block_unit, blocks = "fixture", [[row] for row in rows]
    rng = random.Random(seed)
    best, best_score = None, math.inf
    for _ in range(max(1, restarts)):
        tie = {i: rng.random() for i in range(len(blocks))}
        order = sorted(range(len(blocks)), key=lambda i: (-len(blocks[i]), tie[i]))
        left, right = [], []
        for index in order:
            block = blocks[index]
            if not left:
                left.extend(block)
            elif not right:
                right.extend(block)
            else:
                left_score = _split_objective(rows, left + block, right)
                right_score = _split_objective(rows, left, right + block)
                if left_score < right_score or (left_score == right_score and rng.random() < 0.5):
                    left.extend(block)
                else:
                    right.extend(block)
        if left and right:
            score = _split_objective(rows, left, right)
            if score < best_score:
                best, best_score = (left[:], right[:]), score
    if best is None:
        raise ValueError("block split could not produce two non-empty halves")
    return best[0], best[1], float(best_score), block_unit


def _quantiles(values):
    clean = sorted(float(x) for x in values if x is not None and math.isfinite(float(x)))
    if not clean:
        return {"n": 0, "min": None, "p10": None, "median": None, "p90": None, "max": None, "sd": None}
    def pct(p):
        pos = (len(clean) - 1) * p
        lo = int(pos)
        hi = min(lo + 1, len(clean) - 1)
        return clean[lo] * (hi - pos) + clean[hi] * (pos - lo)
    return {
        "n": len(clean), "min": clean[0], "p10": pct(0.10),
        "median": statistics.median(clean), "p90": pct(0.90),
        "max": clean[-1], "sd": statistics.stdev(clean) if len(clean) > 1 else 0.0,
    }


def _fit(rows, *, source_release_sha256, canonical_snapshot_sha256,
         competition_id, approved_licences, regularization):
    return fit_model_11_unordered_historical_snapshot(
        rows, source_release_sha256=source_release_sha256,
        canonical_snapshot_sha256=canonical_snapshot_sha256,
        competition_id=competition_id, approved_training_licences=approved_licences,
        regularization=float(regularization), minimum_rows=20,
    )


def _identified_subspace(rows, model, *, weak_direction_count=5):
    data, _ = _INFO.information_matrix(rows, model)
    values, vectors = np.linalg.eigh(data)
    tolerance = max(1e-12, abs(float(values[-1])) * 1e-10)
    positive = values > tolerance
    identified_values = values[positive]
    identified_vectors = vectors[:, positive]
    weak_count = min(weak_direction_count, len(identified_values))
    # The full quotient-space span can be identical whenever all teams remain
    # connected. Track the least-informed identified directions, not that
    # otherwise uninformative full-space complement of the gauge nulls.
    weak_basis = identified_vectors[:, :weak_count]
    smallest = float(identified_values[0]) if len(identified_values) else None
    condition = (
        float(identified_values[-1] / identified_values[0])
        if len(identified_values) and identified_values[0] > 0 else None
    )
    return weak_basis, int(np.sum(~positive)), float(tolerance), int(np.sum(positive)), smallest, condition


def _invariant_parameters(model):
    teams = sorted(model.attack)
    attack_mean = statistics.mean(model.attack[t] for t in teams)
    defence_mean = statistics.mean(model.defence[t] for t in teams)
    return {
        "attack": {t: float(model.attack[t] - attack_mean) for t in teams},
        "defence": {t: float(model.defence[t] - defence_mean) for t in teams},
        "intercept_attack_defence_invariant": float(model.intercept + attack_mean - defence_mean),
        "home_advantage": float(model.home_advantage),
    }


def _parameter_variation(fits):
    if not fits:
        return {"team_attack_centered": {}, "team_defence_centered": {},
                "intercept_attack_defence_invariant": _quantiles([]),
                "home_advantage": _quantiles([])}
    teams = sorted(set.intersection(*(set(x["attack"]) for x in fits)))
    return {
        "team_attack_centered": {
            team: _quantiles([x["attack"][team] for x in fits]) for team in teams
        },
        "team_defence_centered": {
            team: _quantiles([x["defence"][team] for x in fits]) for team in teams
        },
        "intercept_attack_defence_invariant": _quantiles(
            [x["intercept_attack_defence_invariant"] for x in fits]
        ),
        "home_advantage": _quantiles([x["home_advantage"] for x in fits]),
    }


def run_repeated_diagnostics(records, baseline_report, *, source_release_sha256,
                             canonical_snapshot_sha256, approved_licences,
                             target_count=12, repetitions=20, seed=20261215,
                             regularizations=(0.05, 0.2)):
    if repetitions < 2:
        raise ValueError("repetitions must be at least 2")
    approved = {x.casefold() for x in approved_licences}
    ranked = []
    for group in baseline_report.get("season_groups", []):
        values = [
            value for item in group.get("split_sample_stability", [])
            if item.get("status") == "fitted"
            for key in ("attack_rank_correlation_between_halves", "defence_rank_correlation_between_halves")
            if (value := item.get(key)) is not None and math.isfinite(value)
        ]
        cid = group.get("competition_id", "").casefold()
        league = any(token in cid for token in ("league", "bundesliga", "serie", "divisi", "liga", "premier", "segunda"))
        excluded = any(token in cid for token in ("cup", "world-cup", "champions", "europa", "conference"))
        if values and league and not excluded:
            ranked.append((statistics.median(values), group["competition_id"], group["season"]))
    ranked.sort(key=lambda item: (item[0], item[1], item[2]))
    by_competition = defaultdict(list)
    for row in records:
        if row.upstream_licence.strip().casefold() in approved:
            by_competition[row.competition_id].append(row)

    season_reports = []
    for baseline_score, competition, season in ranked[:target_count]:
        rows = [r for r in by_competition.get(competition, []) if r.season.strip() == season]
        season_report = {
            "competition_id": competition, "season": season,
            "baseline_split_rank_correlation": baseline_score,
            "fixture_count": len(rows), "team_count": len(_team_role_counts(rows)),
            "regularization_results": [],
        }
        for regularization in regularizations:
            split_results = []
            all_parameter_fits = []
            for repetition in range(repetitions):
                split_seed = seed + repetition * 1009 + int(hashlib.sha256(
                    f"{competition}:{season}:{regularization}".encode()
                ).hexdigest()[:8], 16)
                try:
                    left_rows, right_rows, split_score, split_block_unit = stratified_block_split(rows, seed=split_seed)
                    left = _fit(left_rows, source_release_sha256=source_release_sha256,
                                 canonical_snapshot_sha256=canonical_snapshot_sha256,
                                 competition_id=competition, approved_licences=approved_licences,
                                 regularization=regularization)
                    right = _fit(right_rows, source_release_sha256=source_release_sha256,
                                  canonical_snapshot_sha256=canonical_snapshot_sha256,
                                  competition_id=competition, approved_licences=approved_licences,
                                  regularization=regularization)
                    left_teams, right_teams = set(left.attack), set(right.attack)
                    if left_teams != right_teams:
                        raise ValueError("split halves do not retain identical team participation")
                    left_basis, left_nullity, left_tol, left_rank, left_min_eigen, left_condition = _identified_subspace(left_rows, left)
                    right_basis, right_nullity, right_tol, right_rank, right_min_eigen, right_condition = _identified_subspace(right_rows, right)
                    angles = np.degrees(subspace_angles(left_basis, right_basis))
                    lp, rp = _invariant_parameters(left), _invariant_parameters(right)
                    common = sorted(set(lp["attack"]) & set(rp["attack"]))
                    split_results.append({
                        "repetition": repetition, "status": "fitted",
                        "left_fixture_count": len(left_rows), "right_fixture_count": len(right_rows),
                        "stratification_objective": split_score,\n                        "split_block_unit": split_block_unit,
                        "left_home_away_team_coverage": len(left_teams),
                        "right_home_away_team_coverage": len(right_teams),
                        "left_unpenalized_nullity": left_nullity,
                        "right_unpenalized_nullity": right_nullity,
                        "left_rank_tolerance": left_tol, "right_rank_tolerance": right_tol,
                        "weak_identified_direction_count_left": int(left_basis.shape[1]),
                        "weak_identified_direction_count_right": int(right_basis.shape[1]),
                        "identified_information_rank_left": left_rank,
                        "identified_information_rank_right": right_rank,
                        "smallest_positive_information_eigenvalue_left": left_min_eigen,
                        "smallest_positive_information_eigenvalue_right": right_min_eigen,
                        "positive_subspace_condition_number_left": left_condition,
                        "positive_subspace_condition_number_right": right_condition,
                        "principal_angle_degrees": [float(x) for x in angles],
                        "maximum_principal_angle_degrees": float(np.max(angles)) if len(angles) else 0.0,
                        "attack_centered_mae_between_halves": statistics.mean(
                            abs(lp["attack"][team] - rp["attack"][team]) for team in common
                        ),
                        "defence_centered_mae_between_halves": statistics.mean(
                            abs(lp["defence"][team] - rp["defence"][team]) for team in common
                        ),
                        "intercept_invariant_difference": abs(
                            lp["intercept_attack_defence_invariant"] - rp["intercept_attack_defence_invariant"]
                        ),
                        "home_advantage_difference": abs(lp["home_advantage"] - rp["home_advantage"]),
                    })
                    all_parameter_fits.extend((lp, rp))
                except (ValueError, PermissionError, RuntimeError, ArithmeticError, np.linalg.LinAlgError) as exc:
                    split_results.append({"repetition": repetition, "status": "failed", "reason": str(exc)})
            fitted_splits = [x for x in split_results if x["status"] == "fitted"]
            metrics = (
                "maximum_principal_angle_degrees", "attack_centered_mae_between_halves",
                "defence_centered_mae_between_halves", "intercept_invariant_difference",
                "home_advantage_difference",
            )
            regularization_report = {
                "regularization": float(regularization),
                "status": "fitted" if fitted_splits else "failed",
                "requested_repetitions": repetitions,
                "successful_repetitions": len(fitted_splits),
                "failed_repetitions": len(split_results) - len(fitted_splits),
                "split_results": split_results,
                "split_variation_summaries": {
                    metric: _quantiles([x[metric] for x in fitted_splits]) for metric in metrics
                },
                "identified_parameter_split_sample_ranges": _parameter_variation(all_parameter_fits),
                "uncertainty_interpretation": (
                    "Empirical variation across repeated stratified half-sample fits; "
                    "not a confidence interval, posterior interval, or sampling distribution."
                ),
            }
            season_report["regularization_results"].append(regularization_report)
        season_reports.append(season_report)

    return {
        "analysis_schema": "model-11-wfd-repeated-stratified-stability-v1",
        "created_at_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "source": baseline_report.get("source", {}),
        "method": {
            "split": "repeated deterministic whole-round or whole-date block allocation balancing each team's home and away exposure separately; fixture-level fallback only when block metadata is insufficient",
            "parameter_comparison": "gauge-invariant centered team effects and intercept + mean attack - mean defence",
            "subspace_comparison": "principal angles between the five weakest positive-eigenvalue directions of data-only Fisher information",
            "uncertainty": "empirical repeated split-sample variation; not inferential confidence intervals",
            "chronology_used": False,
        },
        "configuration": {"target_seasons": target_count, "repetitions": repetitions, "seed": seed,
                          "regularizations": [float(x) for x in regularizations]},
        "season_results": season_reports,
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
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--baseline-report", required=True, type=Path)
    parser.add_argument("--source-release-sha256", required=True)
    parser.add_argument("--expected-canonical-sha256", required=True)
    parser.add_argument("--approved-training-license", action="append", default=[])
    parser.add_argument("--target-count", type=int, default=12)
    parser.add_argument("--repetitions", type=int, default=20)
    parser.add_argument("--seed", type=int, default=20261215)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    records, digest, _ = _BASE.load_snapshot(args.input, expected_sha256=args.expected_canonical_sha256)
    baseline = json.loads(args.baseline_report.read_text(encoding="utf-8"))
    report = run_repeated_diagnostics(
        records, baseline, source_release_sha256=args.source_release_sha256,
        canonical_snapshot_sha256=digest, approved_licences=args.approved_training_license,
        target_count=args.target_count, repetitions=args.repetitions, seed=args.seed,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"output": str(args.output), "season_count": len(report["season_results"]),
                      "repetitions": args.repetitions}, indent=2))


if __name__ == "__main__":
    main()
