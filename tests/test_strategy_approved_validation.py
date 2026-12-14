from datetime import datetime, timedelta, timezone
import hashlib
import json

import pytest

from omegaplus_engine.strategy.approved_validation import prepare_approved_hypothesis_validation
from omegaplus_engine.strategy.contracts import StrategyCandidate
from omegaplus_engine.strategy.hypothesis_registry import ResearchHypothesisRegistry
from omegaplus_engine.strategy.registry import ExperimentRegistry

UTC = timezone.utc
BASE = datetime(2036, 1, 1, tzinfo=UTC)


def make_candidate():
    return StrategyCandidate(
        market_id="over_2_5",
        strategy_family="poisson_decay",
        parameters={"half_life_days": 90, "prior_strength": 8},
        code_version="test:approved-validation",
        hypothesis="Validate a settled-evidence research hypothesis.",
    )


def make_proposal(candidate):
    identity = {
        "market_id": candidate.market_id,
        "candidate_id": candidate.candidate_id,
        "benchmark_id": "baseline-v1",
        "evidence_fingerprint": "sha256:" + "b" * 64,
    }
    fingerprint = hashlib.sha256(
        json.dumps(identity, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    return {
        "hypothesis_id": "hypothesis_" + fingerprint[:24],
        "hypothesis_fingerprint": fingerprint,
        **identity,
        "source_screening_cycle_id": "screening_test",
        "screening_as_of_utc": BASE.isoformat().replace("+00:00", "Z"),
        "settled_samples": 150,
        "question": "Is the observed degradation reproducible?",
        "required_next_step": "independent_hypothesis_review_and_prospective_validation",
        "status": "awaiting_research_review",
        "candidate_modified": False,
        "experiment_created": False,
        "promotion_eligible": False,
        "deployment_authorized": False,
    }


def protocol():
    return {
        "dataset_fingerprint": "sha256:" + "c" * 64,
        "feature_version": "features-v3",
        "fit_cutoff_utc": BASE + timedelta(days=9),
        "evaluation_windows": (
            (BASE + timedelta(days=10), BASE + timedelta(days=20)),
            (BASE + timedelta(days=21), BASE + timedelta(days=30)),
        ),
        "fold_fit_cutoffs_utc": (BASE + timedelta(days=9), BASE + timedelta(days=20)),
        "benchmark_ids": ("league_prevalence", "baseline-v1"),
        "metric_names": ("brier_score", "log_loss"),
        "holdout_id": "sealed-holdout-2036-01",
        "policy_version": "validation-policy-v1",
        "registered_at_utc": BASE + timedelta(days=2),
    }


def setup_registries(tmp_path, *, approved=True):
    candidate = make_candidate()
    hypotheses = ResearchHypothesisRegistry(tmp_path / "hypotheses.sqlite")
    proposal = make_proposal(candidate)
    hypothesis_id = hypotheses.enqueue(proposal, created_at_utc=BASE)
    if approved:
        hypotheses.record_review(
            hypothesis_id, "approved_for_validation", actor="human-reviewer",
            note="Candidate identity and independent protocol reviewed.",
            occurred_at_utc=BASE + timedelta(days=1),
        )
    return candidate, hypothesis_id, hypotheses, ExperimentRegistry(tmp_path / "experiments.sqlite")


def test_approved_hypothesis_registers_frozen_manifest_without_running_it(tmp_path):
    candidate, hypothesis_id, hypotheses, experiments = setup_registries(tmp_path)
    args = protocol()
    receipt = prepare_approved_hypothesis_validation(
        hypotheses, experiments, hypothesis_id, candidate, **args,
    )
    stored = experiments.get(receipt["experiment_id"])
    assert receipt["status"] == "prepared_for_validation"
    assert receipt["human_approver"] == "human-reviewer"
    assert receipt["evaluation_started"] is False
    assert receipt["promotion_eligible"] is False
    assert stored["status"] == "proposed"
    assert stored["manifest"] == receipt["manifest"]
    assert stored["evaluation_artifact"] is None
    retry = prepare_approved_hypothesis_validation(
        hypotheses, experiments, hypothesis_id, candidate, **args,
    )
    assert retry["experiment_id"] == receipt["experiment_id"]
    assert len(experiments.list_experiments()) == 1
    hypotheses.close()
    experiments.close()


def test_unreviewed_hypothesis_cannot_prepare_validation(tmp_path):
    candidate, hypothesis_id, hypotheses, experiments = setup_registries(tmp_path, approved=False)
    with pytest.raises(ValueError, match="explicit human approval"):
        prepare_approved_hypothesis_validation(
            hypotheses, experiments, hypothesis_id, candidate, **protocol(),
        )
    assert experiments.list_experiments() == []
    hypotheses.close()
    experiments.close()


def test_candidate_must_match_approved_hypothesis_identity(tmp_path):
    candidate, hypothesis_id, hypotheses, experiments = setup_registries(tmp_path)
    altered = StrategyCandidate(
        market_id="over_2_5",
        strategy_family="poisson_decay",
        parameters={"half_life_days": 180, "prior_strength": 8},
        code_version="test:approved-validation",
        hypothesis="Different candidate; must not inherit approval.",
    )
    with pytest.raises(ValueError, match="candidate_id does not match"):
        prepare_approved_hypothesis_validation(
            hypotheses, experiments, hypothesis_id, altered, **protocol(),
        )
    assert experiments.list_experiments() == []
    hypotheses.close()
    experiments.close()


def test_validation_protocol_must_include_pre_registered_scoring_and_benchmark(tmp_path):
    candidate, hypothesis_id, hypotheses, experiments = setup_registries(tmp_path)
    invalid = protocol()
    invalid["metric_names"] = ("accuracy",)
    with pytest.raises(ValueError, match="brier_score and log_loss"):
        prepare_approved_hypothesis_validation(
            hypotheses, experiments, hypothesis_id, candidate, **invalid,
        )
    assert experiments.list_experiments() == []
    hypotheses.close()
    experiments.close()


def test_registration_cannot_predate_human_approval(tmp_path):
    candidate, hypothesis_id, hypotheses, experiments = setup_registries(tmp_path)
    invalid = protocol()
    invalid["registered_at_utc"] = BASE + timedelta(hours=12)
    with pytest.raises(ValueError, match="cannot precede human approval"):
        prepare_approved_hypothesis_validation(
            hypotheses, experiments, hypothesis_id, candidate, **invalid,
        )
    assert experiments.list_experiments() == []
    hypotheses.close()
    experiments.close()
