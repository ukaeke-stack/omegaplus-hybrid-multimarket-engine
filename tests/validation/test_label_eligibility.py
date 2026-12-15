import pytest

from omegaplus_engine.validation.label_eligibility import audit_over_2_5_label_eligibility


CUTOFF = "2025-02-01T00:00:00Z"


def row(**overrides):
    value = {
        "match_id": "m1",
        "target_kickoff_utc": "2025-01-01T15:00:00Z",
        "home_goals": 2,
        "away_goals": 1,
        "result_available_at_utc": "2025-01-01T17:00:00Z",
        "label_observed_at_utc": "2025-01-01T17:05:00Z",
        "label_evidence_status": "verified",
        "label_evidence_ref": "https://evidence.test/m1",
    }
    value.update(overrides)
    return value


def test_pre_cutoff_verified_label_is_eligible_and_market_label_is_derived():
    result = audit_over_2_5_label_eligibility([row()], training_cutoff_utc=CUTOFF)
    entry = result["entries"][0]
    assert result["eligible_label_count"] == 1
    assert entry["eligible_for_over_2_5_supervised_label_history"] is True
    assert entry["over_2_5_label"] is True
    assert result["market"] == "over_2_5"
    assert result["model_training_authorized"] is False


def test_result_available_after_cutoff_is_excluded():
    result = audit_over_2_5_label_eligibility(
        [row(result_available_at_utc=CUTOFF, label_observed_at_utc=CUTOFF)],
        training_cutoff_utc=CUTOFF,
    )
    reasons = result["entries"][0]["exclusion_reasons"]
    assert "result_not_available_by_training_cutoff" in reasons
    assert "label_observed_after_training_cutoff" in reasons


def test_label_observed_before_result_availability_is_excluded():
    result = audit_over_2_5_label_eligibility(
        [row(label_observed_at_utc="2025-01-01T16:59:00Z")],
        training_cutoff_utc=CUTOFF,
    )
    assert "label_observed_before_result_availability" in result["entries"][0]["exclusion_reasons"]


def test_result_availability_before_kickoff_is_excluded():
    result = audit_over_2_5_label_eligibility(
        [row(result_available_at_utc="2025-01-01T14:59:00Z")],
        training_cutoff_utc=CUTOFF,
    )
    assert "result_available_before_target_kickoff" in result["entries"][0]["exclusion_reasons"]


@pytest.mark.parametrize("status", ["unverified", "missing", "conflicting", None])
def test_unverified_or_conflicting_evidence_is_excluded(status):
    result = audit_over_2_5_label_eligibility(
        [row(label_evidence_status=status)], training_cutoff_utc=CUTOFF
    )
    assert "label_evidence_not_verified" in result["entries"][0]["exclusion_reasons"]


def test_missing_evidence_reference_is_excluded():
    result = audit_over_2_5_label_eligibility(
        [row(label_evidence_ref="")], training_cutoff_utc=CUTOFF
    )
    assert "label_evidence_reference_missing" in result["entries"][0]["exclusion_reasons"]


def test_missing_timestamps_are_excluded_without_inventing_values():
    result = audit_over_2_5_label_eligibility(
        [row(result_available_at_utc=None, label_observed_at_utc=None)],
        training_cutoff_utc=CUTOFF,
    )
    reasons = result["entries"][0]["exclusion_reasons"]
    assert "result_availability_timestamp_missing" in reasons
    assert "label_observation_timestamp_missing" in reasons


def test_rejects_duplicate_ids_bad_scores_and_naive_timestamps():
    with pytest.raises(ValueError, match="duplicate match_id"):
        audit_over_2_5_label_eligibility([row(), row()], training_cutoff_utc=CUTOFF)
    with pytest.raises(ValueError, match="non-negative integer"):
        audit_over_2_5_label_eligibility([row(home_goals=True)], training_cutoff_utc=CUTOFF)
    with pytest.raises(ValueError, match="include a timezone"):
        audit_over_2_5_label_eligibility(
            [row(target_kickoff_utc="2025-01-01T15:00:00")], training_cutoff_utc=CUTOFF
        )


def test_future_target_and_empty_history_are_not_eligible():
    future = row(target_kickoff_utc=CUTOFF)
    result = audit_over_2_5_label_eligibility([future], training_cutoff_utc=CUTOFF)
    assert "target_not_kicked_off_before_training_cutoff" in result["entries"][0]["exclusion_reasons"]
    empty = audit_over_2_5_label_eligibility([], training_cutoff_utc=CUTOFF)
    assert empty["record_count"] == 0
    assert empty["model_training_authorized"] is False
