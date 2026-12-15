import copy

import pytest

from omegaplus_engine.labels.training_source_reliability import evaluate_training_source_reliability


def _refs():
    return [
        {"target_match_id": f"m{i}", "market_id": "over_2_5", "outcome": i % 2,
         "result_status": "final", "reference_source_id": "independent-results",
         "verified_at_utc": "2026-12-10T12:00:00Z", "evidence_ref": f"ref:{i}",
         "source_url": "https://reference.example/results"}
        for i in range(1, 7)
    ]


def _observations(source="provider-a", missing=0):
    return [
        {"target_match_id": f"m{i}", "market_id": "over_2_5", "outcome": i % 2,
         "result_status": "final", "source_id": source,
         "available_at_utc": "2026-12-11T12:00:00Z", "evidence_ref": f"obs:{i}",
         "source_url": "https://provider.example/results"}
        for i in range(1, 7 - missing)
    ]


def _approval():
    return {"approved": True, "reviewer_id": "reviewer-1",
            "approval_evidence_ref": "approval:1",
            "independence_attestation_ref": "independence:1",
            "reference_set_id": "reference-set-v1"}


def _policy():
    return {"minimum_paired_samples": 4, "minimum_reference_coverage": 0.8,
            "minimum_agreement_rate": 0.9}


def _evaluate(observations=None, refs=None, approval=None, policy=None):
    return evaluate_training_source_reliability(
        _observations() if observations is None else observations,
        _refs() if refs is None else refs,
        reference_approval=_approval() if approval is None else approval,
        policy=_policy() if policy is None else policy,
        as_of_utc="2026-12-15T00:00:00Z",
    )


def test_high_agreement_passes_with_confidence_interval():
    report = _evaluate()
    source = report["sources"]["provider-a"]
    assert report["passed"] is True
    assert source["agreement_rate"] == 1.0
    assert source["agreement_rate_wilson_95_ci"]["lower"] < 1.0
    assert source["agreement_rate_wilson_95_ci"]["upper"] <= 1.0


def test_mismatch_fails_agreement_threshold():
    observations = _observations()
    observations[0]["outcome"] = 1 - observations[0]["outcome"]
    source = _evaluate(observations=observations)["sources"]["provider-a"]
    assert source["mismatch_count"] == 1
    assert source["passed"] is False
    assert "agreement_below_policy" in source["issues"]


def test_missing_observations_reduce_coverage_not_agreement_denominator():
    source = _evaluate(observations=_observations(missing=2))["sources"]["provider-a"]
    assert source["paired_sample_count"] == 4
    assert source["missing_reference_match_count"] == 2
    assert source["reference_coverage_rate"] == pytest.approx(4 / 6)
    assert source["agreement_rate"] == 1.0
    assert "reference_coverage_below_policy" in source["issues"]


def test_duplicate_source_match_pair_is_rejected():
    observations = _observations()
    observations.append(copy.deepcopy(observations[0]))
    with pytest.raises(ValueError, match="duplicate observation"):
        _evaluate(observations=observations)


def test_reference_source_cannot_be_the_evaluated_source():
    observations = _observations(source="independent-results")
    with pytest.raises(ValueError, match="must differ"):
        _evaluate(observations=observations)


def test_unapproved_reference_set_is_rejected():
    approval = _approval()
    approval["approved"] = False
    with pytest.raises(ValueError, match="explicit approval"):
        _evaluate(approval=approval)


def test_nonfinal_or_future_records_are_rejected():
    refs = _refs()
    refs[0]["result_status"] = "in_progress"
    with pytest.raises(ValueError, match="must have result_status final"):
        _evaluate(refs=refs)


def test_invalid_policy_and_naive_timestamp_are_rejected():
    policy = _policy()
    policy["minimum_agreement_rate"] = 1.1
    with pytest.raises(ValueError, match="between zero and one"):
        _evaluate(policy=policy)
    observations = _observations()
    observations[0]["available_at_utc"] = "2026-12-11T12:00:00"
    with pytest.raises(ValueError, match="include a timezone"):
        _evaluate(observations=observations)


def test_deterministic_fingerprint_and_no_input_mutation():
    observations, refs, approval, policy = _observations(), _refs(), _approval(), _policy()
    before = copy.deepcopy((observations, refs, approval, policy))
    first = _evaluate(observations, refs, approval, policy)
    second = _evaluate(observations, refs, approval, policy)
    assert first["source_reliability_report_fingerprint"] == second["source_reliability_report_fingerprint"]
    assert (observations, refs, approval, policy) == before
    assert first["provider_forecast_accuracy_measured"] is False
