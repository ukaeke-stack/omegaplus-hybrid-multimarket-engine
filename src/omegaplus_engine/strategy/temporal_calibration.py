"""Bind rolling-origin Over 2.5 forecasts to fixture timestamps and calibration.

The wrapper validates that every evaluated fixture belongs to the declared
chronological fold, that its settled label matches the canonical record, and
that the evaluator's fixture identities are complete. It then computes a
separate calibration report from the candidate probabilities. This remains
research evidence: it does not verify provider authenticity or holdout custody.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from datetime import timezone
import hashlib
import json

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.learning.over25_calibration import evaluate_over25_calibration
from omegaplus_engine.strategy.contracts import StrategyCandidate
from omegaplus_engine.strategy.evaluation import EvaluationFold, evaluate_rolling_origin


def _utc_text(value) -> str:
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def bind_temporal_calibration(
    evaluation: Mapping,
    matches: Iterable[MatchRecord],
    folds: Sequence[EvaluationFold],
    *,
    minimum_calibration_samples: int = 100,
    bin_count: int = 10,
) -> dict:
    """Verify evaluator rows against canonical timestamps and add calibration evidence."""
    if not isinstance(evaluation, Mapping):
        raise ValueError("evaluation must be a mapping")
    if evaluation.get("market_id") != "over_2_5":
        raise ValueError("evaluation must target the over_2_5 market")
    if evaluation.get("promotion_eligible") is not False:
        raise ValueError("only explicitly research-only rolling-origin evidence is accepted")
    if isinstance(minimum_calibration_samples, bool) or not isinstance(minimum_calibration_samples, int) or minimum_calibration_samples < 2:
        raise ValueError("minimum_calibration_samples must be an integer of at least two")
    if isinstance(bin_count, bool) or not isinstance(bin_count, int) or not 2 <= bin_count <= 20:
        raise ValueError("bin_count must be an integer from 2 through 20")

    records = tuple(matches)
    if any(not isinstance(row, MatchRecord) for row in records):
        raise ValueError("matches must contain only canonical MatchRecord values")
    by_id = {row.match_id: row for row in records}
    if len(by_id) != len(records):
        raise ValueError("canonical match records must have unique match_id values")

    fold_list = tuple(folds)
    if not fold_list or any(not isinstance(fold, EvaluationFold) for fold in fold_list):
        raise ValueError("at least one valid EvaluationFold is required")
    fold_by_id = {fold.fold_id: fold for fold in fold_list}
    if len(fold_by_id) != len(fold_list):
        raise ValueError("fold IDs must be unique")

    fold_results = evaluation.get("folds")
    forecast_rows = evaluation.get("forecast_rows")
    if not isinstance(fold_results, list) or not isinstance(forecast_rows, list):
        raise ValueError("evaluation must contain fold and match-level forecast rows")
    if {row.get("fold_id") for row in fold_results} != set(fold_by_id):
        raise ValueError("evaluation fold IDs do not match the supplied chronological folds")

    forecasts_by_fold: dict[str, list[dict]] = {key: [] for key in fold_by_id}
    seen_forecasts = set()
    calibration_rows = []
    for index, row in enumerate(forecast_rows):
        if not isinstance(row, Mapping):
            raise ValueError(f"forecast_rows[{index}] must be a mapping")
        match_id, fold_id = row.get("match_id"), row.get("fold_id")
        if not isinstance(match_id, str) or not match_id.strip():
            raise ValueError(f"forecast_rows[{index}].match_id must be non-empty")
        if match_id in seen_forecasts:
            raise ValueError(f"duplicate evaluated fixture: {match_id}")
        seen_forecasts.add(match_id)
        if fold_id not in fold_by_id:
            raise ValueError(f"forecast {match_id} references an unknown fold")
        fixture = by_id.get(match_id)
        if fixture is None:
            raise ValueError(f"forecast fixture {match_id} is missing from canonical match records")
        fold = fold_by_id[fold_id]
        kickoff = fixture.kickoff_utc.astimezone(timezone.utc)
        if not fold.evaluation_start_utc <= kickoff < fold.evaluation_end_utc:
            raise ValueError(f"forecast fixture {match_id} kickoff is outside its assigned fold")
        if fixture.retrieved_at_utc.astimezone(timezone.utc) < kickoff:
            raise ValueError(f"forecast fixture {match_id} has a result retrieval timestamp before kickoff")
        outcome = int(fixture.over_2_5)
        if type(row.get("outcome")) is not int or row["outcome"] != outcome:
            raise ValueError(f"forecast fixture {match_id} outcome does not match its canonical settled score")
        probability = row.get("candidate")
        if isinstance(probability, bool) or not isinstance(probability, (int, float)):
            raise ValueError(f"forecast fixture {match_id} is missing candidate probability")
        calibration_row = {
            "fixture_id": match_id,
            "target_over_2_5": outcome,
            "probability": probability,
        }
        calibration_rows.append(calibration_row)
        forecasts_by_fold[fold_id].append(calibration_row)

    declared_evaluation_ids = evaluation.get("evaluation_fixture_ids")
    if not isinstance(declared_evaluation_ids, list) or set(declared_evaluation_ids) != seen_forecasts:
        raise ValueError("forecast fixture IDs do not exactly match evaluator evaluation fixture IDs")
    if len(declared_evaluation_ids) != len(seen_forecasts):
        raise ValueError("evaluator evaluation fixture IDs contain duplicates")

    declared_training_ids = evaluation.get("training_fixture_ids")
    if not isinstance(declared_training_ids, list) or any(item not in by_id for item in declared_training_ids):
        raise ValueError("evaluator training fixture IDs are incomplete or absent from canonical records")
    if seen_forecasts.intersection(declared_training_ids):
        # Rolling-origin training/evaluation overlap across different folds is valid.
        # This global intersection is therefore diagnostic, not a rejection condition.
        cross_fold_reuse = True
    else:
        cross_fold_reuse = False

    def calibration_status(rows: list[dict]) -> str | None:
        if len(rows) < minimum_calibration_samples:
            return "insufficient_sample_for_standalone_calibration"
        if {row["target_over_2_5"] for row in rows} != {0, 1}:
            return "insufficient_target_class_diversity"
        return None

    overall_status = calibration_status(calibration_rows)
    overall = None if overall_status else evaluate_over25_calibration(
        calibration_rows,
        minimum_sample_size=minimum_calibration_samples,
        bin_count=bin_count,
    )
    per_fold = {}
    for fold_id, rows in forecasts_by_fold.items():
        status = calibration_status(rows)
        if status:
            per_fold[fold_id] = {
                "sample_size": len(rows),
                "calibration_report": None,
                "status": status,
            }
        else:
            per_fold[fold_id] = {
                "sample_size": len(rows),
                "calibration_report": evaluate_over25_calibration(
                    rows, minimum_sample_size=minimum_calibration_samples,
                    bin_count=bin_count,
                ),
                "status": "research_diagnostic",
            }

    payload = {
        "schema": "omegaplus-temporal-calibration-evidence-v1",
        "market_id": "over_2_5",
        "candidate_id": evaluation.get("candidate_id"),
        "source_evaluator_fingerprint": evaluation.get("evidence_fingerprint"),
        "forecast_count": len(calibration_rows),
        "fold_count": len(fold_list),
        "folds": {
            fold_id: {
                "fit_cutoff_utc": _utc_text(fold.fit_cutoff_utc),
                "evaluation_start_utc": _utc_text(fold.evaluation_start_utc),
                "evaluation_end_utc": _utc_text(fold.evaluation_end_utc),
                **per_fold[fold_id],
            }
            for fold_id, fold in fold_by_id.items()
        },
        "overall_calibration": overall,
        "overall_calibration_status": overall_status or "research_diagnostic",
        "canonical_fixture_timestamps_checked": True,
        "forecast_fixture_ids_match_evaluator": True,
        "settled_outcomes_match_canonical_scores": True,
        "cross_fold_training_evaluation_reuse_present": cross_fold_reuse,
        "provider_authenticity_verified": False,
        "holdout_custody_verified": False,
        "research_only": True,
        "forecasting_authorized": False,
        "production_authorized": False,
    }
    fingerprint = hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    ).hexdigest()
    return {**payload, "evidence_fingerprint": "sha256:" + fingerprint}


def evaluate_temporal_calibration(
    candidate: StrategyCandidate,
    matches: Iterable[MatchRecord],
    folds: Sequence[EvaluationFold],
    *,
    champion: StrategyCandidate | None = None,
    minimum_total_samples: int = 1,
    minimum_samples_per_fold: int = 1,
    minimum_calibration_samples: int = 100,
    bootstrap_iterations: int = 2000,
    confidence_level: float = 0.95,
    bootstrap_seed: int = 1729,
    bin_count: int = 10,
) -> dict:
    """Run rolling-origin evaluation, then bind its forecasts to temporal calibration."""
    records = tuple(matches)
    evaluation = evaluate_rolling_origin(
        candidate, records, folds, champion=champion,
        minimum_total_samples=minimum_total_samples,
        minimum_samples_per_fold=minimum_samples_per_fold,
        bootstrap_iterations=bootstrap_iterations,
        confidence_level=confidence_level,
        bootstrap_seed=bootstrap_seed,
    )
    calibration = bind_temporal_calibration(
        evaluation, records, folds,
        minimum_calibration_samples=minimum_calibration_samples,
        bin_count=bin_count,
    )
    return {
        "evaluation": evaluation,
        "temporal_calibration": calibration,
        "status": "research_only_not_promotion_evidence",
        "promotion_eligible": False,
        "forecasting_authorized": False,
        "production_authorized": False,
    }
