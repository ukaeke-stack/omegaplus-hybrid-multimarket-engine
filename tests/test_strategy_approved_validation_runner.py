from datetime import datetime, timedelta, timezone
from dataclasses import replace
import hashlib
import json

import pytest

from omegaplus_engine.data.ingest import MatchRecord, fingerprint_match_records
from omegaplus_engine.strategy.approved_validation import (
    prepare_approved_hypothesis_validation,
    run_approved_hypothesis_validation,
)
from omegaplus_engine.strategy.contracts import StrategyCandidate
from omegaplus_engine.strategy.evaluation import EvaluationFold
from omegaplus_engine.strategy.hypothesis_registry import ResearchHypothesisRegistry
from omegaplus_engine.strategy.registry import ExperimentRegistry

UTC = timezone.utc
BASE = datetime(2036, 1, 1, tzinfo=UTC)


def candidate():
    return StrategyCandidate(
        market_id="over_2_5", strategy_family="poisson_decay",
        parameters={"half_life_days": 90, "prior_strength": 8},
        code_version="test:approved-runner",
        hypothesis="Run a human-approved validation experiment.",
    )


def proposal(item):
    identity = {
        "market_id": item.market_id, "candidate_id": item.candidate_id,
        "benchmark_id": "baseline-v1", "evidence_fingerprint": "sha256:" + "d" * 64,
    }
    fingerprint = hashlib.sha256(
        json.dumps(identity, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return {
        "hypothesis_id": "hypothesis_" + fingerprint[:24],
        "hypothesis_fingerprint": fingerprint, **identity,
        "source_screening_cycle_id": "screening_runner",
        "screening_as_of_utc": BASE.isoformat().replace("+00:00", "Z"),
        "settled_samples": 150, "question": "Is the signal reproducible?",
        "required_next_step": "independent_hypothesis_review_and_prospective_validation",
        "status": "awaiting_research_review", "candidate_modified": False,
        "experiment_created": False, "promotion_eligible": False,
        "deployment_authorized": False,
    }


def setup(tmp_path, *, approved=True):
    item = candidate()
    hypotheses = ResearchHypothesisRegistry(tmp_path / "hypotheses.sqlite")
    hypothesis_id = hypotheses.enqueue(proposal(item), created_at_utc=BASE)
    if approved:
        hypotheses.record_review(
            hypothesis_id, "approved_for_validation", actor="human-reviewer",
            note="Reviewed and approved for controlled validation.",
            occurred_at_utc=BASE + timedelta(days=2),
        )
    experiments = ExperimentRegistry(tmp_path / "experiments.sqlite")
    protocol = {
        "dataset_fingerprint": fingerprint_match_records(records()),
        "feature_version": "features-v3",
        "fit_cutoff_utc": BASE + timedelta(days=8),
        "evaluation_windows": (
            (BASE + timedelta(days=9), BASE + timedelta(days=15)),
            (BASE + timedelta(days=16), BASE + timedelta(days=23)),
        ),
        "fold_fit_cutoffs_utc": (
            BASE + timedelta(days=8), BASE + timedelta(days=15),
        ),
        "benchmark_ids": ("league_prevalence",),
        "metric_names": ("brier_score", "log_loss"),
        "holdout_id": "sealed-holdout",
        "policy_version": "policy-v1",
        "registered_at_utc": BASE + timedelta(days=3),
    }
    receipt = None
    if approved:
        receipt = prepare_approved_hypothesis_validation(
            hypotheses, experiments, hypothesis_id, item, **protocol,
        )
    return item, hypothesis_id, hypotheses, experiments, receipt, protocol


def records():
    teams = (("A", "B"), ("B", "C"), ("C", "A"))
    scores = ((2, 1), (0, 0), (1, 2), (3, 1), (1, 1), (2, 2), (0, 1), (4, 0))
    result = []
    for day in range(1, 24):
        home, away = teams[(day - 1) % len(teams)]
        hg, ag = scores[(day - 1) % len(scores)]
        kickoff = BASE + timedelta(days=day)
        result.append(MatchRecord(
            str(day), kickoff, "League", home, away, hg, ag, "test-source",
            kickoff + timedelta(hours=2),
        ))
    return result


def folds():
    return (
        EvaluationFold("fold-1", BASE + timedelta(days=8),
                       BASE + timedelta(days=9), BASE + timedelta(days=15)),
        EvaluationFold("fold-2", BASE + timedelta(days=15),
                       BASE + timedelta(days=16), BASE + timedelta(days=23)),
    )


def test_approved_runner_persists_research_evidence_and_never_promotes(tmp_path):
    item, hypothesis_id, hypotheses, experiments, receipt, _ = setup(tmp_path)
    result = run_approved_hypothesis_validation(
        hypotheses, experiments, hypothesis_id,
        # Reconstructing the manifest from the preparation receipt is not needed:
        # the registry's exact immutable manifest is used below.
        _manifest_from_receipt(receipt, item),
        records(), folds(), benchmark_id_map={"league_prevalence": "league_prevalence"},
        evaluated_at_utc=BASE + timedelta(days=24), bootstrap_iterations=100,
    )
    stored = experiments.get(result["experiment_id"])
    assert result["status"] == "evaluated_research_only"
    assert result["human_approver"] == "human-reviewer"
    assert result["promotion_eligible"] is False
    assert result["deployment_authorized"] is False
    assert stored["status"] == "evaluated"
    assert stored["evaluation_artifact"]["evidence"]["sample_size"] == 13
    hypotheses.close()
    experiments.close()


def _manifest_from_receipt(receipt, item):
    from omegaplus_engine.strategy.contracts import ExperimentManifest
    raw = receipt["manifest"]
    parse = lambda value: datetime.fromisoformat(value.replace("Z", "+00:00"))
    return ExperimentManifest(
        candidate=item, dataset_fingerprint=raw["dataset_fingerprint"],
        feature_version=raw["feature_version"],
        fit_cutoff_utc=parse(raw["fit_cutoff_utc"]),
        evaluation_windows=tuple((parse(w["start_utc"]), parse(w["end_utc"]))
                                 for w in raw["evaluation_windows"]),
        fold_fit_cutoffs_utc=tuple(parse(v) for v in raw["fold_fit_cutoffs_utc"]),
        benchmark_ids=tuple(raw["benchmark_ids"]), metric_names=tuple(raw["metric_names"]),
        holdout_id=raw["holdout_id"], policy_version=raw["policy_version"],
        research_hypothesis_id=raw.get("research_hypothesis_id"),
        approval_event_id=raw.get("approval_event_id"),
    )


def test_runner_rechecks_human_approval_at_execution_time(tmp_path):
    item, hypothesis_id, hypotheses, experiments, receipt, _ = setup(tmp_path, approved=False)
    with pytest.raises(ValueError, match="currently approved"):
        run_approved_hypothesis_validation(
            hypotheses, experiments, hypothesis_id, None, records(), folds(),
            benchmark_id_map={"league_prevalence": "league_prevalence"},
            evaluated_at_utc=BASE + timedelta(days=24),
        )
    assert experiments.list_experiments() == []
    hypotheses.close()
    experiments.close()


def test_runner_rejects_manifest_not_registered_in_experiment_registry(tmp_path):
    item, hypothesis_id, hypotheses, experiments, receipt, _ = setup(tmp_path)
    manifest = _manifest_from_receipt(receipt, item)
    altered = type(manifest)(
        candidate=item, dataset_fingerprint="sha256:" + "f" * 64,
        feature_version=manifest.feature_version,
        fit_cutoff_utc=manifest.fit_cutoff_utc,
        evaluation_windows=manifest.evaluation_windows,
        fold_fit_cutoffs_utc=manifest.fold_fit_cutoffs_utc,
        benchmark_ids=manifest.benchmark_ids, metric_names=manifest.metric_names,
        holdout_id=manifest.holdout_id, policy_version=manifest.policy_version,
    )
    with pytest.raises(ValueError, match="immutable registered manifest"):
        run_approved_hypothesis_validation(
            hypotheses, experiments, hypothesis_id, altered, records(), folds(),
            benchmark_id_map={"league_prevalence": "league_prevalence"},
            evaluated_at_utc=BASE + timedelta(days=24),
        )
    assert experiments.get(manifest.experiment_id)["status"] == "proposed"
    hypotheses.close()
    experiments.close()



def test_dataset_fingerprint_is_order_independent_and_binds_provenance():
    original = records()
    assert fingerprint_match_records(original) == fingerprint_match_records(list(reversed(original)))
    changed = list(original)
    changed[0] = replace(changed[0], source="different-source")
    assert fingerprint_match_records(original) != fingerprint_match_records(changed)


def test_runner_rejects_dataset_mismatch_before_persisting_evidence(tmp_path):
    item, hypothesis_id, hypotheses, experiments, receipt, _ = setup(tmp_path)
    manifest = _manifest_from_receipt(receipt, item)
    altered_records = list(records())
    altered_records[0] = replace(altered_records[0], home_goals=altered_records[0].home_goals + 1)
    with pytest.raises(ValueError, match="dataset fingerprint differs"):
        run_approved_hypothesis_validation(
            hypotheses, experiments, hypothesis_id, manifest, altered_records, folds(),
            benchmark_id_map={"league_prevalence": "league_prevalence"},
            evaluated_at_utc=BASE + timedelta(days=24),
        )
    stored = experiments.get(manifest.experiment_id)
    assert stored["status"] == "proposed"
    assert stored["fold_comparisons"] == []
    assert stored["evaluation_artifact"] is None
    hypotheses.close()
    experiments.close()


def test_dataset_fingerprint_rejects_duplicate_match_ids():
    duplicate = records()
    duplicate.append(duplicate[0])
    with pytest.raises(ValueError, match="duplicate match_id"):
        fingerprint_match_records(duplicate)


def test_manifest_cannot_be_reused_under_another_hypothesis_approval(tmp_path):
    item, hypothesis_id, hypotheses, experiments, receipt, _ = setup(tmp_path)
    manifest = _manifest_from_receipt(receipt, item)

    other_proposal = proposal(item)
    other_proposal["benchmark_id"] = "independent-baseline-v2"
    other_proposal["evidence_fingerprint"] = "sha256:" + "e" * 64
    identity = {
        "market_id": other_proposal["market_id"],
        "candidate_id": other_proposal["candidate_id"],
        "benchmark_id": other_proposal["benchmark_id"],
        "evidence_fingerprint": other_proposal["evidence_fingerprint"],
    }
    fingerprint = hashlib.sha256(
        json.dumps(identity, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    other_proposal["hypothesis_fingerprint"] = fingerprint
    other_proposal["hypothesis_id"] = "hypothesis_" + fingerprint[:24]
    other_id = hypotheses.enqueue(other_proposal, created_at_utc=BASE)
    hypotheses.record_review(
        other_id, "approved_for_validation", actor="second-human-reviewer",
        note="Separately reviewed hypothesis.", occurred_at_utc=BASE + timedelta(days=2),
    )

    with pytest.raises(ValueError, match="not bound to this hypothesis approval event"):
        run_approved_hypothesis_validation(
            hypotheses, experiments, other_id, manifest, records(), folds(),
            benchmark_id_map={"league_prevalence": "league_prevalence"},
            evaluated_at_utc=BASE + timedelta(days=24),
        )
    assert experiments.get(manifest.experiment_id)["status"] == "proposed"
    hypotheses.close()
    experiments.close()
