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
from typing import Iterable, Sequence

from omegaplus_engine.data.ingest import MatchRecord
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
    if candidate.strategy_family not in {"poisson_decay", "dixon_coles_decay"}:
        raise ValueError(f"{name} uses a strategy family unsupported by the evaluator")


def _candidate_probability(candidate: StrategyCandidate, training: list[MatchRecord],
                           fold: EvaluationFold, fixture: MatchRecord) -> float:
    params = dict(candidate.parameters)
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
    )
    prediction = model.predict(
        home_team=fixture.home_team,
        away_team=fixture.away_team,
        competition=fixture.competition,
    )["over_2_5_probability"]
    if not math.isfinite(prediction) or not 0.0 <= prediction <= 1.0:
        raise ArithmeticError("candidate emitted an invalid Over 2.5 probability")
    return prediction


def _scores(rows: list[dict]) -> dict[str, float]:
    if not rows:
        raise ValueError("cannot score an empty forecast set")
    epsilon = 1e-15
    brier = sum((row["probability"] - row["outcome"]) ** 2 for row in rows) / len(rows)
    log_loss = -sum(
        row["outcome"] * math.log(max(epsilon, row["probability"]))
        + (1 - row["outcome"]) * math.log(max(epsilon, 1 - row["probability"]))
        for row in rows
    ) / len(rows)
    return {"sample_size": len(rows), "brier_score": brier, "log_loss": log_loss}


def evaluate_rolling_origin(
    candidate: StrategyCandidate,
    matches: Iterable[MatchRecord],
    folds: Sequence[EvaluationFold],
    *,
    champion: StrategyCandidate | None = None,
    minimum_total_samples: int = 1,
    minimum_samples_per_fold: int = 1,
) -> dict:
    """Evaluate candidate, prevalence baseline and optional champion on identical fixtures.

    Training rows are restricted to matches whose kickoff and result-availability
    timestamps are both strictly earlier than the fold cutoff. Evaluation windows
    must be chronological and non-overlapping. The final holdout is not accepted
    here; it must remain outside the supplied folds.
    """
    _validate_candidate(candidate, "candidate")
    if champion is not None:
        _validate_candidate(champion, "champion")
        if champion.market_id != candidate.market_id:
            raise ValueError("candidate and champion must use the same market contract")
    if isinstance(minimum_total_samples, bool) or not isinstance(minimum_total_samples, int) or minimum_total_samples < 1:
        raise ValueError("minimum_total_samples must be a positive integer")
    if isinstance(minimum_samples_per_fold, bool) or not isinstance(minimum_samples_per_fold, int) or minimum_samples_per_fold < 1:
        raise ValueError("minimum_samples_per_fold must be a positive integer")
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

    for fold in ordered:
        cutoff = fold.fit_cutoff_utc
        training = [
            row for row in records
            if row.kickoff_utc.astimezone(timezone.utc) < cutoff
            and row.retrieved_at_utc.astimezone(timezone.utc) < cutoff
        ]
        if not training:
            raise ValueError(f"fold {fold.fold_id} has no leakage-safe training rows")
        evaluation = [
            row for row in records
            if fold.evaluation_start_utc <= row.kickoff_utc.astimezone(timezone.utc)
            < fold.evaluation_end_utc
        ]
        if len(evaluation) < minimum_samples_per_fold:
            raise ValueError(f"fold {fold.fold_id} has fewer than minimum_samples_per_fold")
        prevalence = sum(row.over_2_5 for row in training) / len(training)
        fold_rows: dict[str, list[dict]] = {name: [] for name in all_rows}
        for fixture in sorted(evaluation, key=lambda row: (row.kickoff_utc, row.match_id)):
            outcome = int(fixture.over_2_5)
            fold_rows["candidate"].append({
                "match_id": fixture.match_id,
                "probability": _candidate_probability(candidate, training, fold, fixture),
                "outcome": outcome,
            })
            if champion is not None:
                fold_rows["champion"].append({
                    "match_id": fixture.match_id,
                    "probability": _candidate_probability(champion, training, fold, fixture),
                    "outcome": outcome,
                })
            fold_rows["league_prevalence"].append({
                "match_id": fixture.match_id,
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
            "metrics": {name: _scores(rows) for name, rows in fold_rows.items()},
        })

    total = len(all_rows["candidate"])
    if total < minimum_total_samples:
        raise ValueError("evaluation has fewer than minimum_total_samples")
    metrics = {name: _scores(rows) for name, rows in all_rows.items()}
    paired = {}
    for benchmark in (("champion", "league_prevalence") if champion is not None else ("league_prevalence",)):
        paired[benchmark] = {
            "brier_score_delta_candidate_minus_benchmark":
                metrics["candidate"]["brier_score"] - metrics[benchmark]["brier_score"],
            "log_loss_delta_candidate_minus_benchmark":
                metrics["candidate"]["log_loss"] - metrics[benchmark]["log_loss"],
        }
    forecast_rows = [
        {
            "match_id": row["match_id"],
            "outcome": row["outcome"],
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
