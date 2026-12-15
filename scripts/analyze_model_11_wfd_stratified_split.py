"""Stratified split-sample diagnostics for MODEL-11 unordered WFD research.

This wrapper preserves the checksum/licence checks of the canonical analysis CLI,
but assigns fixtures with deterministic team-by-venue balancing before fitting
the two halves. It remains descriptive, non-chronological research only.
"""
from __future__ import annotations

import hashlib
import importlib.util
from pathlib import Path
import statistics

from scipy.stats import spearmanr
from omegaplus_engine.models.model_11_snapshot_training import (
    fit_model_11_unordered_historical_snapshot,
)

_BASE = Path(__file__).with_name("analyze_model_11_wfd_season_aware.py")
_SPEC = importlib.util.spec_from_file_location("model_11_base_analysis", _BASE)
if _SPEC is None or _SPEC.loader is None:
    raise RuntimeError("could not load the canonical MODEL-11 analysis CLI")
_BASE_MODULE = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_BASE_MODULE)


def _rank_correlation(left, right):
    common = sorted(set(left) & set(right))
    if len(common) < 2:
        return None
    value = float(spearmanr([left[key] for key in common],
                            [right[key] for key in common]).statistic)
    return value if value == value else None


def _stratified_halves(rows, seed):
    """Greedily balance each team's home and away representation across halves."""
    ordered = sorted(
        rows,
        key=lambda row: hashlib.sha256(
            f"{seed}:{row.match_id}".encode("utf-8")
        ).digest(),
    )
    totals = {}
    for row in rows:
        for team, venue in ((row.home_team.strip().casefold(), "home"),
                            (row.away_team.strip().casefold(), "away")):
            totals[(team, venue)] = totals.get((team, venue), 0) + 1

    counts = [{key: 0 for key in totals}, {key: 0 for key in totals}]
    halves = [[], []]
    target_rows = len(rows) / 2
    tie_flip = seed & 1
    for row in ordered:
        keys = ((row.home_team.strip().casefold(), "home"),
                (row.away_team.strip().casefold(), "away"))

        def cost(half_index):
            # Evaluate the change in the *global* two-half imbalance objective.
            # The unassigned half contributes a constant, so only the selected
            # half's squared deviation changes for this candidate assignment.
            row_before = len(halves[half_index]) - target_rows
            row_after = row_before + 1
            score = row_after * row_after - row_before * row_before
            for key in keys:
                target = totals[key] / 2
                before = counts[half_index][key] - target
                after = before + 1
                score += 4.0 * (after * after - before * before)
            return score

        left_cost, right_cost = cost(0), cost(1)
        if left_cost < right_cost:
            chosen = 0
        elif right_cost < left_cost:
            chosen = 1
        else:
            chosen = tie_flip
            tie_flip = 1 - tie_flip
        halves[chosen].append(row)
        for key in keys:
            counts[chosen][key] += 1

    coverage = {}
    for key, total in sorted(totals.items()):
        coverage[f"{key[0]}:{key[1]}"] = {
            "total": total, "left": counts[0][key], "right": counts[1][key],
            "represented_in_both_halves": counts[0][key] > 0 and counts[1][key] > 0,
            "splittable_across_halves": total >= 2,
        }
    return halves, coverage


def stratified_split_sample_stability(
    season_rows, *, source_release_sha256, canonical_snapshot_sha256,
    approved_training_licences, regularization, seeds=(17, 37, 73),
):
    results = []
    for seed in seeds:
        halves, venue_coverage = _stratified_halves(season_rows, seed)
        left_rows, right_rows = halves
        all_teams = {
            row.home_team.strip().casefold() for row in season_rows
        } | {
            row.away_team.strip().casefold() for row in season_rows
        }
        left_teams = {
            row.home_team.strip().casefold() for row in left_rows
        } | {row.away_team.strip().casefold() for row in left_rows}
        right_teams = {
            row.home_team.strip().casefold() for row in right_rows
        } | {row.away_team.strip().casefold() for row in right_rows}
        missing_team_halves = sorted(
            team for team in all_teams if team not in left_teams or team not in right_teams
        )
        missing_venue_strata = sorted(
            key for key, value in venue_coverage.items()
            if not value["represented_in_both_halves"]
        )
        try:
            left, right = (
                fit_model_11_unordered_historical_snapshot(
                    half, source_release_sha256=source_release_sha256,
                    canonical_snapshot_sha256=canonical_snapshot_sha256,
                    competition_id=season_rows[0].competition_id,
                    approved_training_licences=approved_training_licences,
                    regularization=regularization, minimum_rows=20,
                )
                for half in halves
            )
        except (ValueError, PermissionError, RuntimeError, ArithmeticError) as exc:
            results.append({
                "seed": seed, "status": "skipped", "reason": str(exc),
                "left_rows": len(left_rows), "right_rows": len(right_rows),
                "teams_in_both_halves": len(left_teams & right_teams),
                "total_teams": len(all_teams),
                "missing_team_halves": missing_team_halves,
                "missing_team_venue_strata": missing_venue_strata,
                "team_venue_coverage": venue_coverage,
            })
            continue

        common_attack = sorted(set(left.attack) & set(right.attack))
        common_defence = sorted(set(left.defence) & set(right.defence))
        results.append({
            "seed": seed, "status": "fitted",
            "left_training_rows": left.training_rows,
            "right_training_rows": right.training_rows,
            "shared_attack_teams": len(common_attack),
            "shared_defence_teams": len(common_defence),
            "teams_in_both_halves": len(left_teams & right_teams),
            "total_teams": len(all_teams),
            "missing_team_halves": missing_team_halves,
            "missing_team_venue_strata": missing_venue_strata,
            "team_venue_coverage": venue_coverage,
            "attack_rank_correlation_between_halves": _rank_correlation(left.attack, right.attack),
            "defence_rank_correlation_between_halves": _rank_correlation(left.defence, right.defence),
            "attack_log_effect_mae_between_halves": statistics.mean(
                abs(left.attack[team] - right.attack[team]) for team in common_attack
            ) if common_attack else None,
            "defence_log_effect_mae_between_halves": statistics.mean(
                abs(left.defence[team] - right.defence[team]) for team in common_defence
            ) if common_defence else None,
            "chronology_used": False, "benchmark_eligible": False,
            "forecasting_authorized": False, "production_authorized": False,
        })
    return results


_BASE_MODULE._split_sample_stability = stratified_split_sample_stability
_ORIGINAL_ANALYZE = _BASE_MODULE.analyze


def _analyze_stratified(*args, **kwargs):
    report = _ORIGINAL_ANALYZE(*args, **kwargs)
    report["analysis_schema"] = "model-11-wfd-stratified-split-analysis-v5"
    report["method"]["split_sample_assignment"] = "deterministic greedy team-by-venue balance; no date or chronology inputs"
    report["method"]["split_sample_strata"] = "each observed team x home/away venue role"
    report["summary"]["split_sample_team_venue_coverage_reported"] = bool(
        report["summary"]["split_sample_diagnostics_enabled"]
    )
    return report


_BASE_MODULE.analyze = _analyze_stratified


def main():
    _BASE_MODULE.main()


if __name__ == "__main__":
    main()
