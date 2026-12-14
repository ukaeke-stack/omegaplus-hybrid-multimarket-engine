from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.api.responses import (
    abstention_response,
    error_response,
    forecast_response,
)
from omegaplus_engine.markets.contracts import Prediction

UTC = timezone.utc
KICKOFF = datetime(2026, 12, 20, 15, tzinfo=UTC)


def _prediction(**overrides):
    values = {
        "match_id": "match-123",
        "market_id": "over_2_5",
        "probabilities": {"over": 0.61, "under": 0.39},
        "generated_at_utc": KICKOFF - timedelta(hours=2),
        "model_id": "over25-specialist",
        "model_version": "0.3.1",
        "fit_cutoff_utc": KICKOFF - timedelta(days=2),
        "dataset_fingerprint": "sha256:dataset",
        "feature_version": "features-v2",
    }
    values.update(overrides)
    return Prediction(**values)


def test_forecast_response_exposes_provenance_and_research_gate():
    result = forecast_response(_prediction())

    assert result["forecast_id"] is None
    assert result["match_id"] == "match-123"
    assert result["market_id"] == "over_2_5"
    assert result["readiness"] == "research_only"
    assert result["probability_kind"] == "binary"
    assert result["probabilities"] == {"over": 0.61, "under": 0.39}
    assert result["generated_at_utc"] == "2026-12-20T13:00:00Z"
    assert result["fit_cutoff_utc"] == "2026-12-18T15:00:00Z"
    assert result["model"] == {"id": "over25-specialist", "version": "0.3.1"}
    assert result["dataset_fingerprint"] == "sha256:dataset"
    assert result["feature_version"] == "features-v2"
    assert result["evaluation"]["status"] == "not_approved_for_serving"
    assert result["abstention"] is None


def test_forecast_response_normalizes_non_utc_aware_timestamps():
    result = forecast_response(
        _prediction(
            generated_at_utc=datetime(2026, 12, 20, 14, tzinfo=timezone(timedelta(hours=1))),
            fit_cutoff_utc=datetime(2026, 12, 18, 16, tzinfo=timezone(timedelta(hours=1))),
        )
    )
    assert result["generated_at_utc"] == "2026-12-20T13:00:00Z"
    assert result["fit_cutoff_utc"] == "2026-12-18T15:00:00Z"


def test_abstention_is_explicit_and_contains_no_fabricated_probability():
    result = abstention_response(
        match_id="match-123",
        market_id="over_2_5",
        code="INSUFFICIENT_COVERAGE",
        message="Required pre-match inputs are unavailable.",
    )
    assert result["status"] == "abstained"
    assert result["forecast_id"] is None
    assert result["abstention"]["code"] == "INSUFFICIENT_COVERAGE"
    assert "probabilities" not in result


@pytest.mark.parametrize(
    ("match_id", "code", "message"),
    [("", "MISSING", "Missing inputs"), ("m1", "", "Missing inputs"), ("m1", "MISSING", "")],
)
def test_abstention_requires_explicit_identity_and_reason(match_id, code, message):
    with pytest.raises(ValueError):
        abstention_response(
            match_id=match_id,
            market_id="over_2_5",
            code=code,
            message=message,
        )


def test_unknown_market_cannot_be_returned_as_abstention():
    with pytest.raises(KeyError, match="Unknown market_id"):
        abstention_response(
            match_id="match-123",
            market_id="unknown-market",
            code="MISSING",
            message="Market is not catalogued.",
        )


def test_error_response_is_machine_readable_and_omits_absent_optional_fields():
    result = error_response(code="MARKET_UNAVAILABLE", message="Market is not enabled.")
    assert result == {"code": "MARKET_UNAVAILABLE", "message": "Market is not enabled."}


def test_error_response_preserves_request_id_and_structured_details():
    result = error_response(
        code="STATE_CHANGED",
        message="Fixture state changed after preview.",
        request_id="request-456",
        details={"current_status": "live"},
    )
    assert result == {
        "code": "STATE_CHANGED",
        "message": "Fixture state changed after preview.",
        "details": {"current_status": "live"},
        "request_id": "request-456",
    }


def test_error_response_rejects_blank_required_fields():
    with pytest.raises(ValueError):
        error_response(code="", message="Invalid.")
    with pytest.raises(ValueError):
        error_response(code="INVALID", message=" ")
    with pytest.raises(ValueError):
        error_response(code="INVALID", message="Invalid.", request_id=" ")
