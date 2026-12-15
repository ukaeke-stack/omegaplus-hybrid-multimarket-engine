"""Chronological rolling-origin benchmark for expected-goals rate estimators.

All models are refit from records available before each fold cutoff. Only
fixtures strictly after the cutoff are scored. This is a research benchmark,
not a promotion or market-authorization mechanism.
"""
from __future__ import annotations

from datetime import datetime, timezone
import math
import random
from typing import Iterable, Sequence

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.result_availability_evidence import ResultAvailabilityEvidence
from omegaplus_engine.markets.goal_distribution import goal_market_probabilities
from omegaplus_engine.models.attack_defence_expected_goals import (
    fit_attack_defence_expected_goals_model,
)
from omegaplus_engine.models.expected_goals import fit_expected_goals_model
from omegaplus_engine.strategy.runner import fit_decayed_goal_rate_model
from omegaplus_engine.validation.metrics import binary_classification_metrics


def _utc(value: datetime) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("fold cutoffs must be timezone-aware datetimes")
    return value.astimezone(timezone.utc)


def _rate_metrics(actual: list[int], predicted: list[float]) -> dict:
    if not actual or len(actual) != len(predicted):
        raise ValueError("rate metrics require equally sized non-empty inputs")
    errors = [p - y for y, p in zip(actual, predicted, strict=True)]
    return {
        "sample_size": len(actual),
        "mae": sum(abs(error) for error in errors) / len(errors),
        "rmse": math.sqrt(sum(error * error for error in errors) / len(errors)),
    }


def _score_predictions(rows: list[MatchRecord], predictions: list[tuple[float, float]]) -> dict:
    home_actual = [row.home_goals for row in rows]
    away_actual = [row.away_goals for row in rows]
    home_pred = [pair[0] for pair in predictions]
    away_pred = [pair[1] for pair in predictions]
    over_probabilities = []
    for home_rate, away_rate in predictions:
        result = goal_market_probabilities(
            home_rate, away_rate, total_goal_lines=(2.5,)
        )
        over_probabilities.append(result["markets"]["total_goals"]["2.5"]["over"])
    over_metrics = binary_classification_metrics(
        [int(row.over_2_5) for row in rows], over_probabilities
    )
    return {
        "sample_size": len(rows),
        "home_goals": _rate_metrics(home_actual, home_pred),
        "away_goals": _rate_metrics(away_actual, away_pred),
        "over_2_5": {
            "brier_score": over_metrics["brier_score"],
            "log_loss": over_metrics["log_loss"],
            "expected_calibration_error": over_metrics["expected_calibration_error"],
            "calibration_bins": over_metrics["calibration_bins"],
        },
    }



def _paired_loss_rows(rows: list[MatchRecord], predictions: list[tuple[float, float]]) -> dict[str, list[float]]:
    """Per-fixture losses used for paired, same-match uncertainty estimates."""
    goal_mae, over_brier, over_log_loss = [], [], []
    epsilon = 1e-15
    for row, (home_rate, away_rate) in zip(rows, predictions, strict=True):
        goal_mae.append((abs(home_rate - row.home_goals) + abs(away_rate - row.away_goals)) / 2)
        probability = goal_market_probabilities(
            home_rate, away_rate, total_goal_lines=(2.5,)
        )["markets"]["total_goals"]["2.5"]["over"]
        outcome = int(row.over_2_5)
        over_brier.append((probability - outcome) ** 2)
        clipped = min(1 - epsilon, max(epsilon, probability))
        over_log_loss.append(
            -(outcome * math.log(clipped) + (1 - outcome) * math.log(1 - clipped))
        )
    return {
        "goals_mae": goal_mae,
        "over_2_5_brier": over_brier,
        "over_2_5_log_loss": over_log_loss,
    }


def _paired_bootstrap_comparison(
    model_losses: dict[str, list[float]],
    baseline_losses: dict[str, list[float]],
    *,
    samples: int = 2000,
    seed: int = 20261215,
) -> dict:
    """Bootstrap paired per-fixture loss differences; negative favours MODEL-11."""
    if samples < 100:
        raise ValueError("bootstrap samples must be at least 100")
    result = {}
    rng = random.Random(seed)
    for metric in model_losses:
        left, right = model_losses[metric], baseline_losses[metric]
        if not left or len(left) != len(right):
            raise ValueError("paired bootstrap requires aligned non-empty fixture losses")
        differences = [a - b for a, b in zip(left, right, strict=True)]
        draws = []
        size = len(differences)
        for _ in range(samples):
            draws.append(sum(differences[rng.randrange(size)] for _ in range(size)) / size)
        draws.sort()
        result[metric] = {
            "mean_loss_difference_model_11_minus_baseline": sum(differences) / size,
            "bootstrap_95_percent_interval": [
                draws[int(0.025 * (samples - 1))],
                draws[int(0.975 * (samples - 1))],
            ],
            "paired_fixture_count": size,
            "interpretation": "negative favours MODEL-11; interval crossing zero is inconclusive",
        }
    return result

def _availability_eligibility_report(rows, evidence):
    """Count evidence by competition, kickoff year and source; do not infer seasons."""
    evidence_by_match = {}
    for item in evidence:
        evidence_by_match.setdefault(item.match_id, []).append(item)
    fields = ("rows", "accepted_exact_publication", "upper_bound_only",
              "proxy_derived", "unknown", "conflicts", "strict_eligible", "excluded")
    groups = {}
    totals = {name: 0 for name in fields}
    for row in rows:
        key = (row.competition, row.kickoff_utc.astimezone(timezone.utc).year, row.source.strip() or "unknown")
        counts = groups.setdefault(key, {name: 0 for name in fields})
        counts["rows"] += 1
        totals["rows"] += 1
        observations = evidence_by_match.get(row.match_id, [])
        conflict = any(item.adjudication_status == "conflict" for item in observations)
        upper = any(item.timestamp_kind in {"first_seen_upper_bound", "archive_capture_upper_bound"} for item in observations)
        exact = (row.result_available_at_utc is not None and bool(row.result_availability_evidence_ids)
                 and any(item.strict_observed_eligibility for item in observations))
        category = "conflicts" if conflict else ("accepted_exact_publication" if exact else ("upper_bound_only" if upper else "unknown"))
        counts[category] += 1
        totals[category] += 1
        if exact and not conflict:
            counts["strict_eligible"] += 1
            totals["strict_eligible"] += 1
        else:
            counts["excluded"] += 1
            totals["excluded"] += 1
    return {
        "grouping": ["competition", "kickoff_year", "source"],
        "season_note": "kickoff_year is reported; competition-specific season boundaries are not inferred",
        "totals": totals,
        "groups": [{"competition": c, "kickoff_year": y, "source": s, **counts}
                   for (c, y, s), counts in sorted(groups.items())],
    }

def benchmark_expected_goals_models(
    history: Iterable[MatchRecord],
    *,
    competition: str,
    fold_cutoffs_utc: Sequence[datetime],
    decayed_half_life_days: float,
    decayed_prior_strength: float,
    availability_evidence: Sequence[ResultAvailabilityEvidence] = (),
) -> dict:
    """Evaluate three rate estimators and a competition-average baseline.

    Cutoffs are explicit rolling origins. The half-life is supplied by the
    caller and must be selected on separate validation folds, never these
    scored folds. Results availability and kickoff must both precede cutoff.
    """
    comp = competition.strip().casefold()
    if not comp:
        raise ValueError("competition must be non-empty")
    rows = list(history)
    if any(not isinstance(row, MatchRecord) for row in rows):
        raise ValueError("history must contain MatchRecord values")
    competition_rows = [
        row for row in rows if row.competition.strip().casefold() == comp
    ]
    match_ids = [row.match_id for row in competition_rows]
    if len(set(match_ids)) != len(match_ids):
        raise ValueError("competition history contains duplicate match_id values")
    evidence_by_id = {}
    for item in availability_evidence:
        if not isinstance(item, ResultAvailabilityEvidence):
            raise ValueError("availability_evidence must contain ResultAvailabilityEvidence records")
        if item.evidence_id in evidence_by_id:
            raise ValueError(f"duplicate evidence_id in availability evidence: {item.evidence_id}")
        evidence_by_id[item.evidence_id] = item

    for row in rows:
        if (not isinstance(row.kickoff_utc, datetime)
                or row.kickoff_utc.tzinfo is None or row.kickoff_utc.utcoffset() is None
                or not isinstance(row.retrieved_at_utc, datetime)
                or row.retrieved_at_utc.tzinfo is None or row.retrieved_at_utc.utcoffset() is None):
            raise ValueError("all match timestamps must be timezone-aware datetimes")
        evidence_ids = tuple(row.result_availability_evidence_ids)
        if len(evidence_ids) != len(set(evidence_ids)):
            raise ValueError(f"duplicate availability evidence reference on match {row.match_id}")
        if row.result_available_at_utc is not None:
            if (not isinstance(row.result_available_at_utc, datetime)
                    or row.result_available_at_utc.tzinfo is None
                    or row.result_available_at_utc.utcoffset() is None):
                raise ValueError("result availability timestamps must be timezone-aware")
            if not evidence_ids:
                raise ValueError(
                    "result availability timestamps require adjudicated evidence identifiers"
                )
            for evidence_id in evidence_ids:
                item = evidence_by_id.get(evidence_id)
                if item is None:
                    raise ValueError(f"record references missing availability evidence: {evidence_id}")
                if item.match_id != row.match_id:
                    raise ValueError(f"availability evidence {evidence_id} belongs to a different match")
                if not item.strict_observed_eligibility:
                    raise ValueError(f"availability evidence {evidence_id} is not accepted exact-publication evidence")
                if item.observed_at_utc < row.kickoff_utc:
                    raise ValueError(f"availability evidence {evidence_id} predates kickoff for match {row.match_id}")
                if item.observed_at_utc != row.result_available_at_utc:
                    raise ValueError(f"availability evidence {evidence_id} timestamp does not match match {row.match_id}")
        elif evidence_ids:
            raise ValueError("result availability evidence identifiers require a resolved timestamp")
        if row.home_goals < 0 or row.away_goals < 0:
            raise ValueError("historical goal counts cannot be negative")
    if (isinstance(decayed_half_life_days, bool)
            or not isinstance(decayed_half_life_days, (int, float))
            or not math.isfinite(decayed_half_life_days)
            or not 0.01 <= decayed_half_life_days <= 3650):
        raise ValueError("decayed_half_life_days must be finite and within [0.01, 3650]")
    if (isinstance(decayed_prior_strength, bool)
            or not isinstance(decayed_prior_strength, (int, float))
            or not math.isfinite(decayed_prior_strength)
            or not 0.000001 <= decayed_prior_strength <= 1_000_000):
        raise ValueError("decayed_prior_strength must be finite and within [0.000001, 1000000]")
    cutoffs = [_utc(value) for value in fold_cutoffs_utc]
    if not cutoffs or cutoffs != sorted(set(cutoffs)):
        raise ValueError("fold_cutoffs_utc must be non-empty, unique, and ascending")
    folds = []
    aggregate: dict[str, list[tuple[MatchRecord, tuple[float, float]]]] = {
        name: [] for name in (
            "model_11_attack_defence",
            "venue_split_shrinkage",
            "time_decayed_venue_split",
            "competition_average",
        )
    }
    for index, cutoff in enumerate(cutoffs):
        next_cutoff = cutoffs[index + 1] if index + 1 < len(cutoffs) else None
        train_candidates = [
            row for row in competition_rows
            if row.kickoff_utc.astimezone(timezone.utc) < cutoff
        ]
        train = [
            row for row in train_candidates
            if row.result_available_at_utc is not None
            and row.result_available_at_utc.astimezone(timezone.utc) < cutoff
        ]
        test_candidates = [
            row for row in competition_rows
            if row.kickoff_utc.astimezone(timezone.utc) > cutoff
            and (next_cutoff is None or row.kickoff_utc.astimezone(timezone.utc) < next_cutoff)
        ]
        test = [
            row for row in test_candidates
            if row.result_available_at_utc is not None
            and row.result_available_at_utc.astimezone(timezone.utc) >= row.kickoff_utc.astimezone(timezone.utc)
        ]
        training_late_results = len(train_candidates) - len(train)
        test_unavailable_results = len(test_candidates) - len(test)
        coverage = len(test) / len(test_candidates) if test_candidates else 0.0
        if len(train) < 20 or len({team for row in train for team in (row.home_team.casefold(), row.away_team.casefold())}) < 4:
            raise ValueError(f"fold {index} has insufficient eligible training history")
        if not test:
            raise ValueError(f"fold {index} has no later fixtures to score")

        attack_model = fit_attack_defence_expected_goals_model(
            train, fit_cutoff_utc=cutoff, competition=competition
        )
        shrinkage_model = fit_expected_goals_model(
            train, fit_cutoff_utc=cutoff
        )
        decay_model = fit_decayed_goal_rate_model(
            train, fit_cutoff_utc=cutoff,
            half_life_days=decayed_half_life_days,
            prior_strength=decayed_prior_strength,
        )
        comp_home = sum(row.home_goals for row in train) / len(train)
        comp_away = sum(row.away_goals for row in train) / len(train)
        predictions_by_model = {name: [] for name in aggregate}
        for fixture in test:
            predictions_by_model["model_11_attack_defence"].append(
                attack_model.predict(home_team=fixture.home_team, away_team=fixture.away_team)
            )
            predictions_by_model["venue_split_shrinkage"].append(
                shrinkage_model.predict(home_team=fixture.home_team, away_team=fixture.away_team, competition=competition)
            )
            predictions_by_model["time_decayed_venue_split"].append(
                decay_model.predict(home_team=fixture.home_team, away_team=fixture.away_team, competition=competition)
            )
            predictions_by_model["competition_average"].append({
                "home_expected_goals": comp_home, "away_expected_goals": comp_away
            })
        fold_result = {
            "fold": index + 1,
            "cutoff_utc": cutoff.isoformat().replace("+00:00", "Z"),
            "training_rows": len(train),
            "test_rows": len(test),
            "data_quality": {
                "training_candidates_before_result_availability_filter": len(train_candidates),
                "training_rows_excluded_result_unavailable_at_cutoff": training_late_results,
                "training_rows_missing_result_availability_evidence": sum(row.result_available_at_utc is None for row in train_candidates),
                "test_fixture_candidates_in_fold_window": len(test_candidates),
                "test_fixtures_excluded_result_unavailable_at_kickoff": test_unavailable_results,
                "test_fixtures_missing_result_availability_evidence": sum(row.result_available_at_utc is None for row in test_candidates),
                "test_scoring_coverage": coverage,
            },
            "models": {},
        }
        for name, model_predictions in predictions_by_model.items():
            pairs = [(float(p["home_expected_goals"]), float(p["away_expected_goals"]))
                     for p in model_predictions]
            fold_result["models"][name] = _score_predictions(test, pairs)
            aggregate[name].extend(zip(test, pairs, strict=True))
        folds.append(fold_result)

    overall = {}
    for name, values in aggregate.items():
        overall[name] = _score_predictions(
            [row for row, _ in values], [pair for _, pair in values]
        )
    model_11_rows = [row for row, _ in aggregate["model_11_attack_defence"]]
    model_11_pairs = [pair for _, pair in aggregate["model_11_attack_defence"]]
    model_11_losses = _paired_loss_rows(model_11_rows, model_11_pairs)
    paired_comparisons = {}
    for baseline_name in (
        "venue_split_shrinkage", "time_decayed_venue_split", "competition_average"
    ):
        baseline_rows = [row for row, _ in aggregate[baseline_name]]
        baseline_pairs = [pair for _, pair in aggregate[baseline_name]]
        if baseline_rows != model_11_rows:
            raise RuntimeError("candidate models did not score an identical fixture set")
        paired_comparisons[baseline_name] = _paired_bootstrap_comparison(
            model_11_losses, _paired_loss_rows(baseline_rows, baseline_pairs)
        )

    return {
        "competition": competition,
        "input_quality": {
            "input_rows": len(rows),
            "competition_rows": len(competition_rows),
            "non_competition_rows_ignored": len(rows) - len(competition_rows),
            "duplicate_competition_match_ids": 0,
        },
        "availability_eligibility": _availability_eligibility_report(competition_rows, availability_evidence),
        "fold_count": len(folds),
        "folds": folds,
        "overall": overall,
        "paired_comparisons": paired_comparisons,
        "protocol": {
            "type": "rolling_origin_chronological",
            "paired_uncertainty": "deterministic fixture-level paired bootstrap, 2000 resamples",
            "training_requires_kickoff_and_result_availability_before_cutoff": True,
            "test_fixtures_are_strictly_after_fold_cutoff": True,
            "time_decay_half_life_days": decayed_half_life_days,
            "time_decay_prior_strength": decayed_prior_strength,
            "hyperparameter_selection": "half-life and prior strength must be selected on separate validation data",
            "market_scope": "over_2_5_only",
            "promotion_authorized": False,
        },
    }
