from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.data.result_poll_ledger import ResultAvailabilityInterval
from omegaplus_engine.data.prospective_result_eligibility import (
    evaluate_observed_result_cutoff,
)

UTC = timezone.utc
OBSERVED = datetime(2026, 12, 25, 10, 0, tzinfo=UTC)
CUTOFF = OBSERVED + timedelta(minutes=5)


def evaluate(interval, *, cutoff=CUTOFF, collection_kind="prospective"):
    return evaluate_observed_result_cutoff(
        interval, cutoff_utc=cutoff, collection_kind=collection_kind
    )


def test_prospective_observation_by_cutoff_passes_only_timing_subgate():
    interval = ResultAvailabilityInterval(None, OBSERVED.isoformat(), None)
    decision = evaluate(interval)
    assert decision.gate_passed is True
    assert decision.reason_code == "observed_completed_by_cutoff"
    assert decision.observed_completion_upper_bound_utc == OBSERVED


def test_completion_after_cutoff_fails():
    interval = ResultAvailabilityInterval(None, (CUTOFF + timedelta(microseconds=1)).isoformat(), None)
    decision = evaluate(interval)
    assert decision.gate_passed is False
    assert decision.reason_code == "completion_after_cutoff"


def test_missing_completion_is_reported_separately():
    decision = evaluate(ResultAvailabilityInterval(None, None, None))
    assert decision.reason_code == "completion_not_observed"


def test_missing_upper_bound_flag_fails_closed():
    interval = ResultAvailabilityInterval(None, OBSERVED.isoformat(), None, False)
    decision = evaluate(interval)
    assert decision.reason_code == "missing_completion_upper_bound"
    assert decision.gate_passed is False


@pytest.mark.parametrize("timestamp", ["not-a-timestamp", "2026-12-25T10:00:00"])
def test_invalid_or_naive_observation_timestamp_fails_closed(timestamp):
    decision = evaluate(ResultAvailabilityInterval(None, timestamp, None))
    assert decision.reason_code == "invalid_completion_upper_bound"
    assert decision.observed_completion_upper_bound_utc is None


def test_historical_backfill_is_excluded_even_when_timestamp_precedes_cutoff():
    interval = ResultAvailabilityInterval(None, OBSERVED.isoformat(), None)
    decision = evaluate(interval, collection_kind="historical_backfill")
    assert decision.gate_passed is False
    assert decision.reason_code == "historical_backfill_excluded"


def test_cutoff_must_be_timezone_aware():
    interval = ResultAvailabilityInterval(None, OBSERVED.isoformat(), None)
    with pytest.raises(ValueError, match="timezone-aware"):
        evaluate(interval, cutoff=datetime(2026, 12, 25, 11, 0))


def test_invalid_interval_and_collection_kind_are_rejected():
    with pytest.raises(TypeError, match="ResultAvailabilityInterval"):
        evaluate(object())
    with pytest.raises(ValueError, match="collection_kind"):
        evaluate(ResultAvailabilityInterval(None, OBSERVED.isoformat(), None), collection_kind="unknown")


from omegaplus_engine.data.result_poll_ledger import ResultPollLedger
from omegaplus_engine.data.prospective_result_eligibility import (
    evaluate_ledger_observed_result_cutoff,
)


def append_completed(ledger, *, observed_at, collection_kind="prospective", fixture="fx-1"):
    ledger.append(
        provider_id="provider-a",
        provider_fixture_id=fixture,
        canonical_fixture_id="canonical-1",
        request_started_at_utc=observed_at - timedelta(seconds=2),
        response_received_at_utc=observed_at,
        ledger_append_started_at_utc=observed_at + timedelta(seconds=1),
        source_endpoint="https://provider.example/results",
        http_status=200,
        raw_payload=b'{"status":"completed"}',
        result_state="completed",
        provenance={"adapter": "test"},
        collection_kind=collection_kind,
    )


def test_ledger_evaluator_reads_prospective_completion(tmp_path):
    ledger = ResultPollLedger(tmp_path / "polls.sqlite")
    append_completed(ledger, observed_at=OBSERVED)
    decision = evaluate_ledger_observed_result_cutoff(
        ledger, provider_id="provider-a", provider_fixture_id="fx-1", cutoff_utc=CUTOFF
    )
    assert decision.gate_passed is True
    assert decision.reason_code == "observed_completed_by_cutoff"


def test_ledger_evaluator_never_uses_historical_backfill_as_prospective(tmp_path):
    ledger = ResultPollLedger(tmp_path / "polls.sqlite")
    append_completed(ledger, observed_at=OBSERVED, collection_kind="historical_backfill")
    decision = evaluate_ledger_observed_result_cutoff(
        ledger, provider_id="provider-a", provider_fixture_id="fx-1", cutoff_utc=CUTOFF
    )
    assert decision.gate_passed is False
    assert decision.reason_code == "historical_backfill_excluded"
    assert decision.observed_completion_upper_bound_utc is None


def test_ledger_evaluator_uses_prospective_rows_only_when_history_is_also_present(tmp_path):
    ledger = ResultPollLedger(tmp_path / "polls.sqlite")
    append_completed(
        ledger, observed_at=OBSERVED - timedelta(days=10),
        collection_kind="historical_backfill"
    )
    late_observation = CUTOFF + timedelta(minutes=1)
    append_completed(ledger, observed_at=late_observation, collection_kind="prospective")
    decision = evaluate_ledger_observed_result_cutoff(
        ledger, provider_id="provider-a", provider_fixture_id="fx-1", cutoff_utc=CUTOFF
    )
    assert decision.gate_passed is False
    assert decision.reason_code == "completion_after_cutoff"
    assert decision.observed_completion_upper_bound_utc == late_observation


def test_ledger_evaluator_rejects_non_ledger_input():
    with pytest.raises(TypeError, match="ResultPollLedger"):
        evaluate_ledger_observed_result_cutoff(
            object(), provider_id="provider-a", provider_fixture_id="fx-1", cutoff_utc=CUTOFF
        )
