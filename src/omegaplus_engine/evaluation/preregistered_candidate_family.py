"""Preregistered, common-dataset candidate-family evaluation for Over 2.5.

The v1 paired block permutation procedure is fixed here: chronological
non-overlapping blocks of length max(2, round(n ** (1/3))) are formed; the
candidate-minus-baseline per-fixture loss differences are summed within each
block; the null distribution sign-flips whole block sums. Exact enumeration is
used for <=16 blocks; otherwise a deterministic 20,000-draw Monte Carlo test
is used. Two-sided raw p-values are adjusted by Holm's step-down procedure
against the plan's family_alpha. This is research evidence, not authority.
"""
from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timezone
import hashlib
import itertools
import math
import random

from omegaplus_engine.evaluation.expected_goals_holdout import _over_2_5_probability
from omegaplus_engine.evaluation.protected_holdout import (
    ProtectedHoldoutDataset,
    run_preregistered_holdout_evaluation,
)
from omegaplus_engine.models.governed_expected_goals import GovernedExpectedGoalsCandidate
from omegaplus_engine.validation.metrics import binary_classification_metrics

_METHOD = "paired_block_permutation_v1"
_MONTE_CARLO_DRAWS = 20_000


def _utc(value: datetime, field: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc)


def _loss(label: int, probability: float, metric: str) -> float:
    if metric == "brier_score":
        return (probability - label) ** 2
    clipped = min(1.0 - 1e-15, max(1e-15, probability))
    return -(label * math.log(clipped) + (1 - label) * math.log(1 - clipped))


def _block_permutation_p_value(differences: list[float], *, seed: int) -> dict:
    """Two-sided block sign-flip test; negative differences favour candidate."""
    n = len(differences)
    block_length = max(2, round(n ** (1.0 / 3.0)))
    block_sums = [
        sum(differences[start:start + block_length])
        for start in range(0, n, block_length)
    ]
    observed = abs(sum(block_sums) / n)
    blocks = len(block_sums)
    tolerance = 1e-12
    if blocks <= 16:
        extreme = 0
        total = 1 << blocks
        for mask in range(total):
            statistic = abs(sum(
                value if (mask >> index) & 1 else -value
                for index, value in enumerate(block_sums)
            ) / n)
            if statistic >= observed - tolerance:
                extreme += 1
        p_value = extreme / total
        method = "exact_block_sign_flip"
        draws = total
    else:
        rng = random.Random(seed)
        extreme = 0
        for _ in range(_MONTE_CARLO_DRAWS):
            statistic = abs(sum(
                value if rng.getrandbits(1) else -value
                for value in block_sums
            ) / n)
            if statistic >= observed - tolerance:
                extreme += 1
        p_value = (extreme + 1) / (_MONTE_CARLO_DRAWS + 1)
        method = "monte_carlo_block_sign_flip"
        draws = _MONTE_CARLO_DRAWS
    return {
        "raw_p_value": p_value,
        "observed_absolute_mean_loss_delta": observed,
        "block_length": block_length,
        "block_count": blocks,
        "permutation_method": method,
        "permutation_draws": draws,
        "delta_convention": "candidate_minus_baseline; negative favours candidate",
    }


def _holm_adjust(comparisons: list[dict], family_alpha: float) -> list[dict]:
    ordered = sorted(range(len(comparisons)), key=lambda i: comparisons[i]["raw_p_value"])
    adjusted = [1.0] * len(comparisons)
    running = 0.0
    count = len(ordered)
    for rank, index in enumerate(ordered):
        value = min(1.0, (count - rank) * comparisons[index]["raw_p_value"])
        running = max(running, value)
        adjusted[index] = running
    for index, item in enumerate(comparisons):
        item["holm_adjusted_p_value"] = adjusted[index]
        item["family_alpha"] = family_alpha
        item["reject_null_after_holm"] = adjusted[index] <= family_alpha
    return comparisons


def run_preregistered_expected_goals_candidate_family(
    ledger,
    plan,
    *,
    candidates: Mapping[str, GovernedExpectedGoalsCandidate],
    load_holdout,
) -> dict:
    """Evaluate every registered frozen candidate on the exact same protected rows.

    Candidate artifacts and the baseline must match the registered plan before
    the protected loader is invoked. All candidates are rechecked after loading.
    The only supported v1 test is paired_block_permutation_v1.
    """
    from omegaplus_engine.evaluation.preregistered_plan import PreregisteredEvaluationPlan
    from omegaplus_engine.evaluation.preregistration_ledger import PreregistrationLedger

    if not isinstance(ledger, PreregistrationLedger):
        raise TypeError("ledger must be a PreregistrationLedger")
    if not isinstance(plan, PreregisteredEvaluationPlan):
        raise TypeError("plan must be a PreregisteredEvaluationPlan")
    if plan.paired_test_method != _METHOD:
        raise ValueError(f"unsupported preregistered paired test method: {plan.paired_test_method}")
    if not isinstance(candidates, Mapping) or set(candidates) != set(plan.candidate_ids):
        raise ValueError("candidate mapping must contain exactly every preregistered candidate")
    expected_artifacts = dict(plan.candidate_artifact_fingerprints)
    for candidate_id in plan.candidate_ids:
        candidate = candidates[candidate_id]
        if not isinstance(candidate, GovernedExpectedGoalsCandidate):
            raise TypeError(f"candidate {candidate_id} must be GovernedExpectedGoalsCandidate")
        if candidate.training_authorized is not True:
            raise PermissionError(f"candidate {candidate_id} lacks explicit training authorization")
        if candidate.evaluation_authorized or candidate.forecasting_authorized or candidate.production_authorized:
            raise PermissionError(f"candidate {candidate_id} has an unexpected downstream authorization")
        if candidate.artifact_fingerprint != expected_artifacts[candidate_id]:
            raise ValueError(f"candidate {candidate_id} artifact does not match preregistration")

    start = _utc(datetime.fromisoformat(plan.holdout_start_utc.replace("Z", "+00:00")), "holdout_start_utc")
    end = _utc(datetime.fromisoformat(plan.holdout_end_utc.replace("Z", "+00:00")), "holdout_end_utc")
    for candidate_id, candidate in candidates.items():
        if _utc(candidate.fit_cutoff_utc, f"{candidate_id}.fit_cutoff_utc") >= start:
            raise ValueError(f"candidate {candidate_id} fit cutoff must precede holdout start")

    def evaluate(dataset: ProtectedHoldoutDataset, registered_plan: PreregisteredEvaluationPlan) -> dict:
        if not isinstance(dataset, ProtectedHoldoutDataset):
            raise TypeError("protected loader must return ProtectedHoldoutDataset")
        if dataset.dataset_fingerprint != registered_plan.dataset_fingerprint:
            raise ValueError("protected dataset fingerprint does not match preregistration")
        if len(dataset.records) < registered_plan.minimum_holdout_rows:
            raise ValueError("protected holdout has fewer rows than preregistered minimum")
        for row in dataset.records:
            kickoff = _utc(row.kickoff_utc, f"{row.match_id}.kickoff_utc")
            if kickoff < start or kickoff >= end:
                raise ValueError(f"fixture {row.match_id} falls outside preregistered holdout window")

        for candidate_id, candidate in candidates.items():
            if candidate.artifact_fingerprint != expected_artifacts[candidate_id]:
                raise ValueError(f"candidate {candidate_id} artifact changed after holdout loading")
            if candidate.training_authorized is not True:
                raise PermissionError(f"candidate {candidate_id} training authorization changed after holdout loading")
            if candidate.evaluation_authorized or candidate.forecasting_authorized or candidate.production_authorized:
                raise PermissionError(f"candidate {candidate_id} authorization changed before evaluation")

        # The block test is chronological: never let the loader's incidental
        # tuple order determine which fixtures share a dependence block.
        ordered_records = tuple(sorted(
            dataset.records,
            key=lambda row: (_utc(row.kickoff_utc, f"{row.match_id}.kickoff_utc"), row.match_id),
        ))
        labels = [int(row.over_2_5) for row in ordered_records]
        probabilities: dict[str, list[float]] = {}
        candidate_results = []
        for candidate_id in registered_plan.candidate_ids:
            candidate = candidates[candidate_id]
            values = []
            for row in ordered_records:
                prediction = candidate.predict(
                    home_team=row.home_team,
                    away_team=row.away_team,
                    competition=row.competition,
                )
                probability = _over_2_5_probability(
                    float(prediction["home_expected_goals"]),
                    float(prediction["away_expected_goals"]),
                )
                if not math.isfinite(probability) or not 0 <= probability <= 1:
                    raise ValueError(f"candidate {candidate_id} produced an invalid probability")
                values.append(probability)
            probabilities[candidate_id] = values
            candidate_results.append({
                "candidate_id": candidate_id,
                "artifact_fingerprint": candidate.artifact_fingerprint,
                "metrics": binary_classification_metrics(labels, values),
            })

        # Prediction is executable candidate code. Recompute the protected
        # dataset digest and every artifact fingerprint after scoring so a
        # mutable nested model or hostile predict implementation cannot alter
        # the evaluated artifact/data while the report retains pre-score IDs.
        if ProtectedHoldoutDataset.compute_fingerprint(dataset.records) != registered_plan.dataset_fingerprint:
            raise ValueError("protected dataset changed during candidate evaluation")
        for candidate_id, candidate in candidates.items():
            if candidate.artifact_fingerprint != expected_artifacts[candidate_id]:
                raise ValueError(f"candidate {candidate_id} artifact changed during evaluation")
            if candidate.training_authorized is not True:
                raise PermissionError(f"candidate {candidate_id} training authorization changed during evaluation")
            if candidate.evaluation_authorized or candidate.forecasting_authorized or candidate.production_authorized:
                raise PermissionError(f"candidate {candidate_id} downstream authorization changed during evaluation")

        baseline_id = registered_plan.baseline_candidate_id
        comparisons = []
        for candidate_id in registered_plan.candidate_ids:
            if candidate_id == baseline_id:
                continue
            differences = [
                _loss(label, probabilities[candidate_id][i], registered_plan.primary_metric)
                - _loss(label, probabilities[baseline_id][i], registered_plan.primary_metric)
                for i, label in enumerate(labels)
            ]
            seed_material = f"{registered_plan.plan_fingerprint}:{candidate_id}:{baseline_id}"
            seed = int(hashlib.sha256(seed_material.encode()).hexdigest()[:16], 16)
            test = _block_permutation_p_value(differences, seed=seed)
            comparisons.append({
                "candidate_id": candidate_id,
                "baseline_candidate_id": baseline_id,
                "primary_metric": registered_plan.primary_metric,
                "mean_loss_delta": sum(differences) / len(differences),
                **test,
            })
        comparisons = _holm_adjust(comparisons, registered_plan.family_alpha)
        return {
            "schema": "omegaplus-preregistered-candidate-family-evaluation-v1",
            "market_scope": "over_2_5",
            "preregistration_plan_id": registered_plan.plan_id,
            "preregistration_plan_fingerprint": registered_plan.plan_fingerprint,
            "protected_dataset_fingerprint": dataset.dataset_fingerprint,
            "candidate_ids": list(registered_plan.candidate_ids),
            "baseline_candidate_id": baseline_id,
            "primary_metric": registered_plan.primary_metric,
            "paired_test_method": registered_plan.paired_test_method,
            "family_alpha": registered_plan.family_alpha,
            "candidate_results": candidate_results,
            "paired_comparisons_vs_baseline": comparisons,
            "common_holdout_match_ids": [row.match_id for row in ordered_records],
            "common_holdout_rows": len(dataset.records),
            "family_evaluation_complete": True,
            "status": "preregistered_candidate_family_evaluation_only",
            "promotion_eligible": False,
            "champion_selected": False,
            "forecasting_authorized": False,
            "production_authorized": False,
            "limitations": [
                "The protected loader is an application boundary and cannot prove that the holdout was never inspected elsewhere.",
                "The paired block sign-flip test assumes exchangeability of block-level signs under the null; block length is fixed by the v1 rule and can affect inference.",
                "Monte Carlo p-values are approximate when more than 16 blocks are present.",
                "Holm adjustment controls family-wise error under arbitrary dependence when the individual p-values are valid; it does not repair invalid test assumptions.",
                "No candidate is selected, promoted, or authorized by this report.",
            ],
        }

    return run_preregistered_holdout_evaluation(
        ledger, plan, load_holdout=load_holdout, evaluate=evaluate
    )
