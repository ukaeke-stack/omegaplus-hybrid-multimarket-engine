"""Chronological holdout evaluation for the Over 2.5 expected-goals candidate.

The evaluator scores only fixtures at/after the frozen model cutoff. It derives
P(total goals >= 3) from the independent Poisson total-goals distribution and
reports proper scoring metrics. It does not tune or promote the model.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import math
from typing import Sequence

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.models.governed_expected_goals import GovernedExpectedGoalsCandidate
from omegaplus_engine.validation.metrics import binary_classification_metrics


def _utc(value: datetime, field: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc)


def _over_2_5_probability(home_rate: float, away_rate: float) -> float:
    total_rate = home_rate + away_rate
    # For independent Poisson variables, their sum is Poisson(lambda_home + lambda_away).
    under_or_equal_two = math.exp(-total_rate) * (
        1.0 + total_rate + (total_rate * total_rate / 2.0)
    )
    probability = 1.0 - under_or_equal_two
    return min(1.0, max(0.0, probability))


def evaluate_expected_goals_holdout(
    candidate: GovernedExpectedGoalsCandidate,
    holdout_records: Sequence[MatchRecord],
    *,
    evaluation_cutoff_utc: datetime,
    minimum_rows: int = 100,
    probability_threshold: float = 0.5,
    calibration_bins: int = 10,
) -> dict:
    """Evaluate one frozen candidate on a later, ordered, non-overlapping holdout.

    All holdout fixtures must start on/after candidate.fit_cutoff_utc and
    strictly before evaluation_cutoff_utc. No fitting or threshold selection
    occurs here. The caller must supply a genuinely untouched holdout partition.
    """
    if not isinstance(candidate, GovernedExpectedGoalsCandidate):
        raise ValueError("candidate must be a GovernedExpectedGoalsCandidate")
    if candidate.market_scope if hasattr(candidate, "market_scope") else False:
        raise ValueError("unexpected candidate scope metadata")
    if candidate.forecasting_authorized or candidate.production_authorized:
        raise PermissionError("candidate is not authorized for forecasting or production")
    if candidate.evaluation_authorized:
        raise ValueError("candidate inputs must not pre-authorize evaluation")
    fit_cutoff = _utc(candidate.fit_cutoff_utc, "candidate.fit_cutoff_utc")
    evaluation_cutoff = _utc(evaluation_cutoff_utc, "evaluation_cutoff_utc")
    if evaluation_cutoff <= fit_cutoff:
        raise ValueError("evaluation cutoff must be later than model fit cutoff")
    if not isinstance(holdout_records, Sequence) or isinstance(holdout_records, (str, bytes)):
        raise ValueError("holdout_records must be a sequence")
    if isinstance(minimum_rows, bool) or not isinstance(minimum_rows, int) or minimum_rows < 1:
        raise ValueError("minimum_rows must be a positive integer")
    if len(holdout_records) < minimum_rows:
        raise ValueError(f"at least {minimum_rows} holdout records are required")

    seen: set[str] = set()
    previous: datetime | None = None
    labels: list[int] = []
    probabilities: list[float] = []
    scored_rows: list[dict] = []
    for index, record in enumerate(holdout_records):
        if not isinstance(record, MatchRecord):
            raise ValueError(f"holdout_records[{index}] must be a MatchRecord")
        if not record.match_id.strip() or record.match_id in seen:
            raise ValueError("holdout records must have unique non-empty match IDs")
        seen.add(record.match_id)
        kickoff = _utc(record.kickoff_utc, f"holdout kickoff[{record.match_id}]")
        if kickoff < fit_cutoff:
            raise ValueError(f"holdout fixture {record.match_id} overlaps the training period")
        if kickoff >= evaluation_cutoff:
            raise ValueError(f"holdout fixture {record.match_id} is not before evaluation cutoff")
        if previous is not None and kickoff < previous:
            raise ValueError("holdout records must be chronologically ordered")
        previous = kickoff
        if not record.competition.strip() or not record.home_team.strip() or not record.away_team.strip():
            raise ValueError(f"holdout fixture {record.match_id} has incomplete identity")
        prediction = candidate.predict(
            home_team=record.home_team,
            away_team=record.away_team,
            competition=record.competition,
        )
        probability = _over_2_5_probability(
            float(prediction["home_expected_goals"]),
            float(prediction["away_expected_goals"]),
        )
        label = int(record.over_2_5)
        labels.append(label)
        probabilities.append(probability)
        scored_rows.append({
            "match_id": record.match_id,
            "kickoff_utc": kickoff.isoformat().replace("+00:00", "Z"),
            "competition": record.competition,
            "outcome_over_2_5": label,
            "probability_over_2_5": probability,
            "home_expected_goals": prediction["home_expected_goals"],
            "away_expected_goals": prediction["away_expected_goals"],
        })

    metrics = binary_classification_metrics(
        labels, probabilities,
        threshold=probability_threshold,
        calibration_bins=calibration_bins,
    )
    evidence = {
        "evaluation_schema": "omegaplus-expected-goals-holdout-v1",
        "market_scope": "over_2_5",
        "model_training_fingerprint": candidate.training_fingerprint,
        "dataset_fingerprint": candidate.dataset_fingerprint,
        "readiness_audit_fingerprint": candidate.readiness_audit_fingerprint,
        "fit_cutoff_utc": fit_cutoff.isoformat().replace("+00:00", "Z"),
        "evaluation_cutoff_utc": evaluation_cutoff.isoformat().replace("+00:00", "Z"),
        "metrics": metrics,
        "scored_rows": scored_rows,
    }
    encoded = json.dumps(evidence, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return {
        **evidence,
        "evidence_fingerprint": "sha256:" + hashlib.sha256(encoded.encode("utf-8")).hexdigest(),
        "status": "chronological_holdout_evaluation_only",
        "promotion_eligible": False,
        "forecasting_authorized": False,
        "production_authorized": False,
        "limitations": [
            "Holdout records must be an independently reserved partition; the evaluator cannot prove upstream partition isolation.",
            "Expected-goals rates assume independent Poisson home and away scoring.",
            "This evaluation does not compare against bookmaker closing prices or alternative models.",
            "No threshold tuning, calibration fitting, forecasting, or production promotion is performed.",
        ],
    }
