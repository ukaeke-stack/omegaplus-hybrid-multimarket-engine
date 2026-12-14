from datetime import datetime, timezone

import pytest

from omegaplus_engine.data.results_verification import ResultSourceTrustPolicy
from omegaplus_engine.strategy.shadow import ShadowForecastLedger
from omegaplus_engine.strategy.shadow_ingestion_pipeline import (
    ingest_and_evaluate_shadow_window,
)

UTC = timezone.utc
START = datetime(2026, 12, 1, tzinfo=UTC)
END = datetime(2026, 12, 2, tzinfo=UTC)
POLICY = ResultSourceTrustPolicy(frozenset({"provider-a", "provider-b"}))


def _call(ledger, **overrides):
    arguments = {
        "ledger": ledger,
        "market_id": "over_2_5",
        "candidate_id": "candidate-a",
        "records": (),
        "trust_policy": POLICY,
        "benchmark_id": "candidate-b",
        "window_start_utc": START,
        "window_end_utc": END,
        "minimum_samples": 10,
        "bootstrap_replicates": 100,
        "block_size": 5,
        "confidence_level": 0.95,
    }
    arguments.update(overrides)
    return ingest_and_evaluate_shadow_window(**arguments)


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("window_start_utc", datetime(2026, 12, 1), "timezone-aware"),
        ("window_end_utc", START, "earlier"),
        ("minimum_samples", 0, "positive integer"),
        ("minimum_samples", True, "positive integer"),
        ("bootstrap_replicates", 0, "positive integer"),
        ("block_size", -1, "positive integer"),
        ("confidence_level", 1.0, "strictly between"),
        ("confidence_level", float("nan"), "strictly between"),
    ],
)
def test_invalid_contract_is_rejected_before_records_are_consumed(field, value, message):
    ledger = ShadowForecastLedger()
    consumed = []

    def records():
        consumed.append(True)
        return
        yield  # pragma: no cover

    with pytest.raises(ValueError, match=message):
        _call(ledger, records=records(), **{field: value})

    assert consumed == []
    assert ledger.count_settled_forecasts("over_2_5", "candidate-a") == 0
    ledger.close()


def test_valid_bounds_are_normalized_to_utc_before_evaluation():
    ledger = ShadowForecastLedger()
    result = _call(ledger, minimum_samples=1)
    assert result.status == "blocked"
    assert result.blocked_reasons == ("insufficient_verified_settled_window_samples",)
    ledger.close()
