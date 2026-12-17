"""Leakage-aware rolling-origin evaluation for Over 2.5 strategy candidates.

This module evaluates research forecasts only. It does not approve, promote, or
modify a production champion. Every candidate and benchmark is scored on the
same settled fixtures in each chronological fold.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import math
import random
from typing import Iterable, Sequence

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.source_registry import DataSource
from omegaplus_engine.markets.goal_distribution import goal_market_probabilities
from omegaplus_engine.models.governed_expected_goals import (
    GovernedExpectedGoalsInputs, fit_governed_expected_goals,
)
from omegaplus_engine.strategy.contracts import StrategyCandidate
from omegaplus_engine.strategy.runner import fit_decayed_goal_rate_model


@dataclass(frozen=True, slots=True)
class EvaluationFold:
    """A predeclared chronological evaluation window and its training cutoff."""

    fold_id: str
    fit_cutoff_utc: datetime
    evaluation_start_utc: datetime
    evaluation_end_utc: datetime

    def __post_init__(self) -> None:
        if not isinstance(self.fold_id, str) or not self.fold_id.strip():
            raise ValueError("fold_id must be a non-empty string")
        values = (self.fit_cutoff_utc, self.evaluation_start_utc, self.evaluation_end_utc)
        if any(not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None
               for value in values):
            raise ValueError("fold timestamps must be timezone-aware")
        cutoff, start, end = (value.astimezone(timezone.utc) for value in values)
        if not cutoff < start < end:
            raise ValueError("fold must satisfy fit_cutoff < evaluation_start < evaluation_end")
        object.__setattr__(self, "fit_cutoff_utc", cutoff)
        object.__setattr__(self, "evaluation_start_utc", start)
        object.__setattr__(self, "evaluation_end_utc", end)


def _validate_candidate(candidate: StrategyCandidate, name: str) -> None:
    if not isinstance(candidate, StrategyCandidate):
        raise ValueError(f"{name} must be a StrategyCandidate")
    if candidate.market_id != "over_2_5":
        raise ValueError(f"{name} must use the over_2_5 market contract")
    if candidate.strategy_family not in {"poisson_decay", "dixon_coles_decay", "governed_expected_goals"}:
        raise ValueError(f"{name} uses a strategy family unsupported by the evaluator")


def _candidate_probability(candidate: StrategyCandidate, training: list[MatchRecord],
                           fold: EvaluationFold, fixture: MatchRecord,
                           readiness_audit_fingerprint: str | None = None,
                           source_registry: dict[str, DataSource] | None = None) -> float:
    params = dict(candidate.parameters)
    if candidate.strategy_family == "governed_expected_goals":
        if set(params) != {"prior_strength"}:
            raise ValueError(f"candidate {candidate.candidate_id} parameters do not match its family")
        training_rows = tuple(sorted(training, key=lambda row: (row.kickoff_utc, row.match_id)))
        dataset_payload = [
            [row.match_id, row.kickoff_utc.astimezone(timezone.utc).isoformat(),
             row.competition, row.home_team, row.away_team,
             row.home_goals, row.away_goals, row.source,
             row.retrieved_at_utc.astimezone(timezone.utc).isoformat()]
            for row in training_rows
        ]
        dataset_fingerprint = hashlib.sha256(
            json.dumps(dataset_payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        ).hexdigest()
        if readiness_audit_fingerprint is None:
            raise ValueError("governed expected-goals evaluation requires a verified readiness audit fingerprint")
        governed = fit_governed_expected_goals(
            GovernedExpectedGoalsInputs(
                training_records=training_rows,
                dataset_fingerprint=dataset_fingerprint,
                readiness_audit_fingerprint=readiness_audit_fingerprint,
                fit_cutoff_utc=fold.fit_cutoff_utc,
                row_sources={row.match_id: row.source for row in training_rows},
                source_registry=source_registry,
            ),
            training_authorized=True,
            minimum_rows=2,
            prior_strength=params["prior_strength"],
        )
        rates = governed.predict(
            home_team=fixture.home_team,
            away_team=fixture.away_team,
            competition=fixture.competition,
        )
        prediction = goal_market_probabilities(
            rates["home_expected_goals"], rates["away_expected_goals"],
            total_goal_lines=(2.5,), team_goal_lines=(0.5,),
        )["markets"]["total_goals"]["2.5"]["over"]
    else:
        allowed = {"half_life_days", "prior_strength"}
        if candidate.strategy_family == "dixon_coles_decay":
            allowed.add("rho")
        if set(params) != allowed:
            raise ValueError(f"candidate {candidate.candidate_id} parameters do not match its family")
        model = fit_decayed_goal_rate_model(
            training,
            fit_cutoff_utc=fold.fit_cutoff_utc,
            half_life_days=params["half_life_days"],
            prior_strength=params["prior_strength"],
            rho=params.get("rho", 0.0),
            source_registry=source_registry,
        )
        prediction = model.predict(
            home_team=fixture.home_team,
            away_team=fixture.away_team,
            competition=fixture.competition,
        )["over_2_5_probability"]
    if not math.isfinite(prediction) or not 0.0 <= prediction <= 1.0:
        raise ArithmeticError("candidate emitted an invalid Over 2.5 probability")
    return prediction


def _row_loss(row: dict, metric: str) -> float:
    probability, outcome = row["probability"], row["outcome"]
    if metric == "brier_score":
        return (probability - outcome) ** 2
    epsilon = 1e-15
    return -(outcome * math.log(max(epsilon, probability))
             + (1 - outcome) * math.log(max(epsilon, 1 - probability)))


def _scores(rows: list[dict]) -> dict[str, float]:
    if not rows:
        raise ValueError("cannot score an empty forecast set")
    return {
        "sample_size": len(rows),
        "brier_score": sum(_row_loss(row, "brier_score") for row in rows) / len(rows),
        "log_loss": sum(_row_loss(row, "log_loss") for row in rows) / len(rows),
    }


def _percentile(sorted_values: list[float], quantile: float) -> float:
    position = (len(sorted_values) - 1) * quantile
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return sorted_values[lower]
    fraction = position - lower
    return sorted_values[lower] * (1 - fraction) + sorted_values[upper] * fraction


def _paired_bootstrap_interval(candidate_rows: list[dict], benchmark_rows: list[dict],
                               metric: str, *, iterations: int, confidence_level: float,
                               seed: int) -> dict:
    """Percentile interval for paired per-fixture loss differences (candidate - benchmark)."""
    if len(candidate_rows) != len(benchmark_rows) or not candidate_rows:
        raise ValueError("paired bootstrap requires equally sized non-empty forecast sets")
    if [row["match_id"] for row in candidate_rows] != [row["match_id"] for row in benchmark_rows]:
        raise ValueError("paired bootstrap forecasts must contain identical fixtures in identical order")
    differences = [
        _row_loss(candidate_row, metric) - _row_loss(benchmark_row, metric)
        for candidate_row, benchmark_row in zip(candidate_rows, benchmark_rows)
    ]
    rng = random.Random(seed)
    groups: dict[str, list[float]] = {}
    for candidate_row, benchmark_row, difference in zip(candidate_rows, benchmark_rows, differences):
        fold_id = candidate_row.get("fold_id", "all")
        if fold_id != benchmark_row.get("fold_id", "all"):
            raise ValueError("paired bootstrap fold assignments must match")
        groups.setdefault(fold_id, []).append(difference)
    block_sizes = {key: max(1, math.ceil(math.sqrt(len(values)))) for key, values in groups.items()}
    n = len(differences)
    means = []
    for _ in range(iterations):
        sample = []
        for key, values in groups.items():
            group_size = len(values)
            block_size = block_sizes[key]
            group_sample = []
            while len(group_sample) < group_size:
                start = rng.randrange(group_size)
                group_sample.extend(values[(start + offset) % group_size] for offset in range(block_size))
            sample.extend(group_sample[:group_size])
        means.append(sum(sample) / n)
    means.sort()
    alpha = 1.0 - confidence_level
    return {
        "lower": _percentile(means, alpha / 2),
        "upper": _percentile(means, 1 - alpha / 2),
        "method": "paired_stratified_circular_moving_block_bootstrap",
        "block_sizes_by_fold": block_sizes,
        "iterations": iterations,
        "confidence_level": confidence_level,
    }



def _calibration_diagnostics(rows: list[dict], *, bins: int = 10) -> dict:
    """Equal-width reliability table, expected calibration error and maximum error."""
    if not rows:
        raise ValueError("cannot assess calibration on an empty forecast set")
    buckets = [[] for _ in range(bins)]
    for row in rows:
        probability = row["probability"]
        if not math.isfinite(probability) or not 0.0 <= probability <= 1.0:
            raise ValueError("calibration probabilities must be finite and within [0, 1]")
        index = min(bins - 1, int(probability * bins))
        buckets[index].append(row)
    reliability = []
    weighted_error = 0.0
    maximum_error = 0.0
    for index, bucket in enumerate(buckets):
        if not bucket:
            continue
        mean_probability = sum(row["probability"] for row in bucket) / len(bucket)
        observed_frequency = sum(row["outcome"] for row in bucket) / len(bucket)
        error = abs(mean_probability - observed_frequency)
        weighted_error += len(bucket) / len(rows) * error
        maximum_error = max(maximum_error, error)
        reliability.append({
            "bin_lower": index / bins,
            "bin_upper": (index + 1) / bins,
            "sample_size": len(bucket),
            "mean_predicted_probability": mean_probability,
            "observed_frequency": observed_frequency,
            "absolute_calibration_error": error,
        })
    return {
        "bin_count": bins,
        "expected_calibration_error": weighted_error,
        "maximum_calibration_error": maximum_error,
        "reliability_bins": reliability,
    }


def _segment_metrics(rows: list[dict], segment_key: str) -> dict:
    groups: dict[str, list[dict]] = {}
    for row in rows:
        value = row.get(segment_key)
        if not isinstance(value, str) or not value.strip():
            value = "unknown"
        groups.setdefault(value, []).append(row)
    return {
        key: {
            **_scores(group),
            "calibration": _calibration_diagnostics(group),
        }
        for key, group in sorted(groups.items())
    }

def evaluate_rolling_origin(
    candidate: StrategyCandidate,
    matches: Iterable[MatchRecord],
    folds: Sequence[EvaluationFold],
    *,
    champion: StrategyCandidate | None = None,
    minimum_total_samples: int = 1,
    minimum_samples_per_fold: int = 1,
    bootstrap_iterations: int = 2000,
    confidence_level: float = 0.95,
    bootstrap_seed: int = 1729,
    readiness_audit_fingerprint: str | None = None,
    source_registry: dict[str, DataSource] | None = None,
) -> dict:
    """Evaluate candidate, prevalence baseline and optional champion on identical fixtures.

    Training rows are restricted to matches whose kickoff and result-availability
    timestamps are both strictly earlier than the fold cutoff. Evaluation windows
    must be chronological and non-overlapping. The final holdout is not accepted
    here; it must remain outside the supplied folds.
    """
    _validate_candidate(candidate, "candidate")
    if not isinstance(source_registry, dict):
        raise PermissionError("source_registry is required for strategy evaluation")
    if champion is not None:
        _validate_candidate(champion, "champion")
        if champion.market_id != candidate.market_id:
            raise ValueError("candidate and champion must use the same market contract")
    if isinstance(minimum_total_samples, bool) or not isinstance(minimum_total_samples, int) or minimum_total_samples < 1:
        raise ValueError("minimum_total_samples must be a positive integer")
    if isinstance(minimum_samples_per_fold, bool) or not isinstance(minimum_samples_per_fold, int) or minimum_samples_per_fold < 1:
        raise ValueError("minimum_samples_per_fold must be a positive integer")
    if isinstance(bootstrap_iterations, bool) or not isinstance(bootstrap_iterations, int) or bootstrap_iterations < 100:
        raise ValueError("bootstrap_iterations must be an integer of at least 100")
    if isinstance(confidence_level, bool) or not isinstance(confidence_level, (int, float)) or not 0.5 < confidence_level < 1:
        raise ValueError("confidence_level must be between 0.5 and 1.0")
    if isinstance(bootstrap_seed, bool) or not isinstance(bootstrap_seed, int):
        raise ValueError("bootstrap_seed must be an integer")
    normalized_folds = tuple(folds)
    if not normalized_folds or any(not isinstance(fold, EvaluationFold) for fold in normalized_folds):
        raise ValueError("at least one valid EvaluationFold is required")
    ordered = tuple(sorted(normalized_folds, key=lambda item: item.evaluation_start_utc))
    if ordered != normalized_folds:
        raise ValueError("folds must be supplied in chronological order")
    for previous, current in zip(ordered, ordered[1:]):
        if current.evaluation_start_utc < previous.evaluation_end_utc:
            raise ValueError("evaluation folds must not overlap")
        if current.fit_cutoff_utc < previous.fit_cutoff_utc:
            raise ValueError("fold fit cutoffs must be non-decreasing")

    records = tuple(matches)
    if any(not isinstance(row, MatchRecord) for row in records):
        raise ValueError("matches must contain only canonical MatchRecord values")
    ids = [row.match_id for row in records]
    if len(ids) != len(set(ids)):
        raise ValueError("match records must have unique match_id values")
    if any(row.kickoff_utc.tzinfo is None or row.retrieved_at_utc.tzinfo is None for row in records):
        raise ValueError("match timestamps must be timezone-aware")

    all_rows: dict[str, list[dict]] = {"candidate": []}
    if champion is not None:
        all_rows["champion"] = []
    all_rows["league_prevalence"] = []
    fold_results = []
    training_fixture_ids: set[str] = set()
    evaluation_fixture_ids: set[str] = set()

    for fold in ordered:
        cutoff = fold.fit_cutoff_utc
        training = [
            row for row in records
            if row.kickoff_utc.astimezone(timezone.utc) < cutoff
            and row.retrieved_at_utc.astimezone(timezone.utc) < cutoff
        ]
        if not training:
            raise ValueError(f"fold {fold.fold_id} has no leakage-safe training rows")
        training_fixture_ids.update(row.match_id for row in training)
        evaluation = [
            row for row in records
            if fold.evaluation_start_utc <= row.kickoff_utc.astimezone(timezone.utc)
            < fold.evaluation_end_utc
        ]
        if len(evaluation) < minimum_samples_per_fold:
            raise ValueError(f"fold {fold.fold_id} has fewer than minimum_samples_per_fold")
        evaluation_fixture_ids.update(row.match_id for row in evaluation)
        overall_prevalence = sum(row.over_2_5 for row in training) / len(training)
        competition_outcomes: dict[str, list[int]] = {}
        for training_row in training:
            competition_outcomes.setdefault(training_row.competition.strip().casefold(), []).append(
                int(training_row.over_2_5)
            )
        prevalence_by_competition = {
            key: sum(outcomes) / len(outcomes)
            for key, outcomes in competition_outcomes.items()
        }
        fold_rows: dict[str, list[dict]] = {name: [] for name in all_rows}
        for fixture in sorted(evaluation, key=lambda row: (row.kickoff_utc, row.match_id)):
            outcome = int(fixture.over_2_5)
            fold_rows["candidate"].append({
                "match_id": fixture.match_id,
                "fold_id": fold.fold_id,
                "competition": fixture.competition,
                "probability": _candidate_probability(
                    candidate, training, fold, fixture, readiness_audit_fingerprint, source_registry
                ),
                "outcome": outcome,
            })
            if champion is not None:
                fold_rows["champion"].append({
                    "match_id": fixture.match_id,
                    "fold_id": fold.fold_id,
                    "competition": fixture.competition,
                    "probability": _candidate_probability(
                        champion, training, fold, fixture, readiness_audit_fingerprint, source_registry
                    ),
                    "outcome": outcome,
                })
            fixture_competition = fixture.competition.strip().casefold()
            prevalence = prevalence_by_competition.get(fixture_competition, overall_prevalence)
            fold_rows["league_prevalence"].append({
                "match_id": fixture.match_id,
                "fold_id": fold.fold_id,
                "competition": fixture.competition,
                "probability": prevalence,
                "outcome": outcome,
            })
        for name, rows in fold_rows.items():
            all_rows[name].extend(rows)
        fold_results.append({
            "fold_id": fold.fold_id,
            "fit_cutoff_utc": cutoff.isoformat().replace("+00:00", "Z"),
            "evaluation_start_utc": fold.evaluation_start_utc.isoformat().replace("+00:00", "Z"),
            "evaluation_end_utc": fold.evaluation_end_utc.isoformat().replace("+00:00", "Z"),
            "training_sample_size": len(training),
            "evaluation_sample_size": len(evaluation),
            "metrics": {
                name: {
                    **_scores(rows),
                    "calibration": _calibration_diagnostics(rows),
                    "by_competition": _segment_metrics(rows, "competition"),
                }
                for name, rows in fold_rows.items()
            },
        })

    total = len(all_rows["candidate"])
    if total < minimum_total_samples:
        raise ValueError("evaluation has fewer than minimum_total_samples")
    metrics = {
        name: {
            **_scores(rows),
            "calibration": _calibration_diagnostics(rows),
            "by_competition": _segment_metrics(rows, "competition"),
        }
        for name, rows in all_rows.items()
    }
    paired = {}
    for benchmark in (("champion", "league_prevalence") if champion is not None else ("league_prevalence",)):
        paired[benchmark] = {
            "brier_score_delta_candidate_minus_benchmark":
                metrics["candidate"]["brier_score"] - metrics[benchmark]["brier_score"],
            "log_loss_delta_candidate_minus_benchmark":
                metrics["candidate"]["log_loss"] - metrics[benchmark]["log_loss"],
            "brier_score_delta_confidence_interval": _paired_bootstrap_interval(
                all_rows["candidate"], all_rows[benchmark], "brier_score",
                iterations=bootstrap_iterations, confidence_level=float(confidence_level),
                seed=bootstrap_seed,
            ),
            "log_loss_delta_confidence_interval": _paired_bootstrap_interval(
                all_rows["candidate"], all_rows[benchmark], "log_loss",
                iterations=bootstrap_iterations, confidence_level=float(confidence_level),
                seed=bootstrap_seed + 1,
            ),
        }
    forecast_rows = [
        {
            "match_id": row["match_id"],
            "fold_id": row["fold_id"],
            "outcome": row["outcome"],
            "competition": row["competition"],
            **{name: next(item["probability"] for item in all_rows[name]
                          if item["match_id"] == row["match_id"])
               for name in all_rows},
        }
        for row in all_rows["candidate"]
    ]
    evidence = {
        "market_id": candidate.market_id,
        "candidate_id": candidate.candidate_id,
        "champion_candidate_id": champion.candidate_id if champion else None,
        "folds": fold_results,
        "metrics": metrics,
        "paired_deltas": paired,
        "forecast_rows": forecast_rows,
        "training_fixture_ids": sorted(training_fixture_ids),
        "evaluation_fixture_ids": sorted(evaluation_fixture_ids),
        "sample_size": total,
    }
    fingerprint = hashlib.sha256(
        json.dumps(evidence, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    ).hexdigest()
    return {
        **evidence,
        "evidence_fingerprint": f"sha256:{fingerprint}",
        "status": "research_evaluation_not_promotion_evidence",
        "promotion_eligible": False,
    }



def evaluate_candidate_cohort(
    candidates: Sequence[StrategyCandidate],
    matches: Iterable[MatchRecord],
    folds: Sequence[EvaluationFold],
    *,
    champion: StrategyCandidate | None = None,
    minimum_total_samples: int = 1,
    minimum_samples_per_fold: int = 1,
    bootstrap_iterations: int = 5000,
    confidence_level: float = 0.95,
    bootstrap_seed: int = 1729,
    readiness_audit_fingerprint: str | None = None,
    source_registry: dict[str, DataSource] | None = None,
) -> dict:
    """Evaluate a predeclared candidate cohort with family-wise interval correction.

    Bonferroni-adjusted paired intervals cover the full candidate x benchmark x
    metric comparison family. This ranks research candidates; it never promotes.
    """
    cohort = tuple(candidates)
    if not cohort or any(not isinstance(item, StrategyCandidate) for item in cohort):
        raise ValueError("candidates must contain at least one StrategyCandidate")
    identifiers = [item.candidate_id for item in cohort]
    if len(identifiers) != len(set(identifiers)):
        raise ValueError("candidate cohort must not contain duplicate candidate IDs")
    if isinstance(confidence_level, bool) or not isinstance(confidence_level, (int, float)) or not 0.5 < confidence_level < 1:
        raise ValueError("confidence_level must be between 0.5 and 1.0")
    benchmark_count = 2 if champion is not None else 1
    comparison_count = len(cohort) * benchmark_count * 2
    adjusted_confidence = 1.0 - (1.0 - float(confidence_level)) / comparison_count
    records = tuple(matches)
    results = []
    for index, item in enumerate(cohort):
        result = evaluate_rolling_origin(
            item, records, folds, champion=champion,
            minimum_total_samples=minimum_total_samples,
            minimum_samples_per_fold=minimum_samples_per_fold,
            bootstrap_iterations=bootstrap_iterations,
            confidence_level=adjusted_confidence,
            bootstrap_seed=bootstrap_seed + index * 1009,
            readiness_audit_fingerprint=readiness_audit_fingerprint,
            source_registry=source_registry,
        )
        results.append(result)
    comparison_key = "champion" if champion is not None else "league_prevalence"
    ranked = sorted(
        results,
        key=lambda result: (
            result["metrics"]["candidate"]["brier_score"],
            result["metrics"]["candidate"]["log_loss"],
            result["candidate_id"],
        ),
    )
    ranking = []
    for position, result in enumerate(ranked, start=1):
        comparison = result["paired_deltas"][comparison_key]
        brier_upper = comparison["brier_score_delta_confidence_interval"]["upper"]
        log_upper = comparison["log_loss_delta_confidence_interval"]["upper"]
        ranking.append({
            "rank": position,
            "candidate_id": result["candidate_id"],
            "brier_score": result["metrics"]["candidate"]["brier_score"],
            "log_loss": result["metrics"]["candidate"]["log_loss"],
            "comparison_benchmark": comparison_key,
            "familywise_adjusted_confidence_level": adjusted_confidence,
            "comparison_count": comparison_count,
            "beats_benchmark_on_both_metrics_with_adjusted_intervals": (
                brier_upper < 0 and log_upper < 0
            ),
            "research_status": "candidate_research_rank_only",
        })
    evidence = {
        "market_id": cohort[0].market_id,
        "candidate_ids": identifiers,
        "benchmark_candidate_id": champion.candidate_id if champion else None,
        "requested_confidence_level": float(confidence_level),
        "familywise_adjusted_confidence_level": adjusted_confidence,
        "comparison_count": comparison_count,
        "ranking": ranking,
        "candidate_evaluations": results,
        "promotion_eligible": False,
        "status": "research_cohort_not_promotion_evidence",
    }
    evidence["evidence_fingerprint"] = "sha256:" + hashlib.sha256(
        json.dumps(evidence, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    ).hexdigest()
    return evidence
