from __future__ import annotations

import copy

import pytest

from omegaplus_engine.labels.training_preflight import assess_over_2_5_training_preflight


def reports():
    fingerprint = "f" * 64
    return {
        "dataset_readiness": {"dataset_fingerprint": fingerprint, "ready_for_next_research_gate": True},
        "dataset_quality": {"dataset_fingerprint": fingerprint, "passed": True},
        "feature_temporal_integrity": {"dataset_fingerprint": fingerprint, "passed": True},
        "feature_dependency_lineage": {"passed": True},
        "label_eligibility": {"market": "over_2_5", "record_count": 100, "eligible_label_count": 99},
    }


def test_all_passing_audits_open_only_the_next_research_gate():
    result = assess_over_2_5_training_preflight(**reports())
    assert result["ready_for_next_research_gate"] is True
    assert result["label_eligibility"]["ratio"] == 0.99
    assert result["model_training_authorized"] is False
    assert result["market_activation_changed"] is False
    assert result["production_ready"] is False


def test_failed_component_blocks_preflight():
    inputs = reports()
    inputs["feature_temporal_integrity"]["passed"] = False
    result = assess_over_2_5_training_preflight(**inputs)
    assert result["ready_for_next_research_gate"] is False
    assert "feature_temporal_integrity_gate_failed" in result["failures"]


def test_label_eligibility_below_threshold_blocks_preflight():
    inputs = reports()
    inputs["label_eligibility"]["eligible_label_count"] = 97
    result = assess_over_2_5_training_preflight(**inputs)
    assert "point_in_time_label_eligibility_below_threshold" in result["failures"]


def test_mismatched_dataset_fingerprints_are_rejected():
    inputs = reports()
    inputs["dataset_quality"]["dataset_fingerprint"] = "e" * 64
    with pytest.raises(ValueError, match="fingerprints do not match"):
        assess_over_2_5_training_preflight(**inputs)


def test_other_market_is_not_accepted():
    inputs = reports()
    inputs["label_eligibility"]["market"] = "btts"
    result = assess_over_2_5_training_preflight(**inputs)
    assert "unsupported_or_missing_label_market" in result["failures"]
    assert result["market"] == "over_2_5"


def test_inputs_are_not_mutated_and_bad_counts_rejected():
    inputs = reports()
    before = copy.deepcopy(inputs)
    assess_over_2_5_training_preflight(**inputs)
    assert inputs == before
    inputs["label_eligibility"]["record_count"] = 0
    with pytest.raises(ValueError, match="positive record_count"):
        assess_over_2_5_training_preflight(**inputs)


@pytest.mark.parametrize("value", [-0.1, 1.1, True])
def test_invalid_label_threshold_is_rejected(value):
    with pytest.raises(ValueError, match="between zero and one"):
        assess_over_2_5_training_preflight(**reports(), minimum_label_eligibility_ratio=value)
