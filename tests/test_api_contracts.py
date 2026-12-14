"""Consumer/provider contract checks for the proposed OMEGAPLUS API.

These tests validate consumer requests and provider response fixtures against OpenAPI.
They do not call a server: no provider endpoint exists yet.
"""
import math
import sys
from pathlib import Path

import pytest
import yaml
from jsonschema import Draft7Validator, FormatChecker, RefResolver
from openapi_spec_validator import validate_spec

# The contract workflow installs schema validators only; expose the src-layout
# package without requiring an editable install in that lightweight job.
SRC_PATH = Path(__file__).parents[1] / "src"
sys.path.insert(0, str(SRC_PATH))

from omegaplus_engine.markets.catalog import get_market, list_markets

SPEC_PATH = Path(__file__).parents[1] / "openapi" / "omegaplus-v1.yaml"
SPEC = yaml.safe_load(SPEC_PATH.read_text(encoding="utf-8"))
SCHEMAS = SPEC["components"]["schemas"]
BASE = {"openapi": SPEC["openapi"], "components": SPEC["components"]}


def validator(name: str) -> Draft7Validator:
    schema = SCHEMAS[name]
    resolver = RefResolver.from_schema(BASE)
    return Draft7Validator(schema, resolver=resolver, format_checker=FormatChecker())


def assert_valid(name: str, payload: dict) -> None:
    errors = sorted(validator(name).iter_errors(payload), key=lambda error: list(error.path))
    assert not errors, "; ".join(error.message for error in errors)


def assert_invalid(name: str, payload: dict) -> None:
    assert list(validator(name).iter_errors(payload)), f"{name} unexpectedly accepted {payload!r}"


def assert_probability_semantics(distribution: dict, tolerance: float = 1e-6) -> None:
    """Validate cross-field probability rules that JSON Schema cannot express."""
    # Check finiteness before schema bounds so NaN and infinities share one
    # explicit rejection path instead of relying on validator-specific errors.
    for item in distribution.get("outcomes", []):
        value = item.get("value")
        assert isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value), (
            "Probability values must be finite numbers"
        )
    assert_valid("ProbabilityDistribution", distribution)
    kind = distribution["kind"]
    outcomes = distribution["outcomes"]
    names = [item["outcome"] for item in outcomes]
    assert len(names) == len(set(names)), "Probability outcome names must be unique"
    if kind == "binary":
        assert len(outcomes) == 2, "Binary distributions require exactly two outcomes"
    if kind in {"binary", "categorical"}:
        total = sum(item["value"] for item in outcomes)
        assert math.isfinite(total), "Probability total must be finite"
        assert abs(total - 1.0) <= tolerance, f"Probability total {total} is outside tolerance"
    if kind == "event_set":
        assert distribution.get("event_set_definition"), "Event sets require an explicit definition"


def test_openapi_document_is_valid() -> None:
    validate_spec(SPEC)


def assert_market_request_known(payload: dict) -> None:
    """Reject opaque but unknown market identifiers at the catalogue boundary."""
    try:
        get_market(payload["market_id"])
    except KeyError as exc:
        raise AssertionError(str(exc)) from exc


def assert_forecast_request_eligible(payload: dict) -> None:
    """Enforce request purpose against the catalogue's current approval state.

    Research requests are limited to markets explicitly marked research.
    Serving requires an approved lifecycle; the current catalogue has none.
    """
    assert_market_request_known(payload)
    market = get_market(payload["market_id"])
    purpose = payload["purpose"]
    if purpose == "research":
        assert market.status == "research", (
            f"{market.market_id} is {market.status}; research requests require a research market"
        )
        return
    if purpose == "serving":
        assert market.status == "approved", (
            f"{market.market_id} is not approved for serving (catalogue status: {market.status})"
        )
        return
    raise AssertionError(f"Unsupported forecast purpose: {purpose}")


def assert_forecast_market_alignment(payload: dict) -> None:
    """Bind a forecast response's distribution to its canonical market definition."""
    market = get_market(payload["market_id"])
    expected_lifecycle = "research_only" if market.status == "research" else "planned"
    assert payload["lifecycle"] == expected_lifecycle
    distribution = payload["probability"]
    assert distribution["kind"] == market.probability_kind
    actual_outcomes = {item["outcome"] for item in distribution["outcomes"]}
    assert actual_outcomes == set(market.outcomes), (
        f"{market.market_id} requires exactly {market.outcomes}, got {sorted(actual_outcomes)}"
    )
    assert_probability_semantics(distribution)


# Consumer contract: request body shape and prohibited client-owned prediction fields.
def test_consumer_forecast_request_is_valid() -> None:
    payload = {
        "fixture_id": "fixture_opaque",
        "market_id": "over_2_5",
        "requested_at": "2026-12-14T10:10:00Z",
        "forecast_cutoff_utc": "2026-12-14T10:05:00+00:00",
        "purpose": "research",
    }
    assert_valid("ForecastRequest", payload)
    assert_forecast_request_eligible(payload)


def test_consumer_forecast_request_rejects_unknown_catalogue_market() -> None:
    payload = {
        "fixture_id": "fixture_opaque",
        "market_id": "over_2_75",
        "requested_at": "2026-12-14T10:10:00Z",
        "forecast_cutoff_utc": "2026-12-14T10:05:00Z",
        "purpose": "research",
    }
    assert_valid("ForecastRequest", payload)
    with pytest.raises(AssertionError, match="Unknown market_id"):
        assert_market_request_known(payload)


@pytest.mark.parametrize("market_id", ["over_0_5", "over_1_5", "over_3_5", "over_4_5", "match_result_1x2", "double_chance", "draw_no_bet", "both_teams_to_score", "home_team_over_0_5", "away_team_over_0_5", "half_time_result", "half_time_full_time", "total_corners_9_5", "total_cards_4_5", "correct_score", "asian_handicap"])
def test_research_request_rejects_planned_markets(market_id: str) -> None:
    with pytest.raises(AssertionError, match="research requests require a research market"):
        assert_forecast_request_eligible({"market_id": market_id, "purpose": "research"})


@pytest.mark.parametrize("market_id", ["over_2_5", "over_0_5", "match_result_1x2"])
def test_serving_request_rejects_unapproved_markets(market_id: str) -> None:
    with pytest.raises(AssertionError, match="not approved for serving"):
        assert_forecast_request_eligible({"market_id": market_id, "purpose": "serving"})


def test_every_catalogue_market_has_a_complete_contract_distribution() -> None:
    for market in list_markets():
        probability = 1.0 / len(market.outcomes)
        distribution = {
            "kind": market.probability_kind,
            "outcomes": [{"outcome": outcome, "value": probability} for outcome in market.outcomes],
        }
        if market.probability_kind == "event_set":
            distribution["event_set_definition"] = f"Test definition for {market.market_id}"
        payload = {
            "market_id": market.market_id,
            "lifecycle": "research_only" if market.status == "research" else "planned",
            "probability": distribution,
        }
        assert_forecast_market_alignment(payload)


@pytest.mark.parametrize("field", ["probability", "confidence", "odds", "model_version", "settlement", "outcome"])
def test_consumer_cannot_submit_engine_owned_values(field: str) -> None:
    payload = {
        "fixture_id": "fixture_opaque",
        "market_id": "over_2_5",
        "requested_at": "2026-12-14T10:10:00Z",
        "forecast_cutoff_utc": "2026-12-14T10:05:00Z",
        "purpose": "research",
        field: 0.9,
    }
    assert_invalid("ForecastRequest", payload)


# Provider contract: representative server payloads must satisfy documented response schemas.
def test_provider_fixture_payload_contract() -> None:
    assert_valid("Fixture", {
        "fixture_id": "fixture_opaque",
        "status": "scheduled",
        "kickoff_utc": "2026-12-14T18:30:00Z",
        "competition": {"id": "competition_opaque", "name": "Competition"},
        "home_team": {"id": "home_opaque", "name": "Home"},
        "away_team": {"id": "away_opaque", "name": "Away"},
        "identity_status": "verified",
        "source_freshness": {"state": "current", "last_verified_at": "2026-12-14T10:00:00Z"},
    })


def test_provider_forecast_result_contract() -> None:
    payload = {
        "forecast_id": "forecast_opaque",
        "state": "succeeded",
        "fixture_id": "fixture_opaque",
        "market_id": "over_2_5",
        "lifecycle": "research_only",
        "generated_at": "2026-12-14T10:10:03Z",
        "forecast_cutoff_utc": "2026-12-14T10:10:00Z",
        "model": {"model_id": "model_opaque", "version": "v0"},
        "data": {"dataset_fingerprint": "sha256:example", "feature_version": "features-v1", "coverage": "synthetic-test-only"},
        "probability": {"kind": "binary", "outcomes": [{"outcome": "over", "value": 0.61}, {"outcome": "under", "value": 0.39}]},
        "uncertainty": {"method": "test-method", "summary": "Synthetic contract fixture only"},
        "warnings": [],
        "settlement_definition": "90 minutes plus stoppage time; extra time excluded",
        "market_definition_version": "market-v1",
        "settlement_definition_version": "settlement-v1",
    }
    assert_valid("ForecastResult", payload)
    assert_forecast_market_alignment(payload)


def test_provider_abstention_contract() -> None:
    assert_valid("Abstention", {
        "forecast_id": "forecast_opaque",
        "state": "abstained",
        "reason_code": "INSUFFICIENT_COVERAGE",
        "message": "Synthetic contract fixture only.",
        "generated_at": "2026-12-14T10:10:03Z",
    })


@pytest.mark.parametrize("lifecycle,availability", [
    ("planned", "not_evaluated"),
    ("research_only", "insufficient_data"),
    ("prospective_tracking", "stale_data"),
    ("approved", "available"),
    ("approved", "unavailable"),
    ("approved", "not_supported"),
])
def test_provider_market_readiness_state_contract(lifecycle: str, availability: str) -> None:
    assert_valid("MarketAvailability", {
        "market_id": "over_2_5",
        "lifecycle": lifecycle,
        "fixture_availability": availability,
        "reason_codes": [],
        "evaluated_at": "2026-12-14T10:05:00Z",
    })


def test_provider_error_envelope_contract() -> None:
    assert_valid("ErrorEnvelope", {
        "error": {
            "code": "MARKET_NOT_APPROVED",
            "message": "This market is not approved for serving.",
            "retryable": False,
            "request_id": "request_opaque",
            "details": {},
        }
    })


def test_probability_bounds_are_enforced() -> None:
    assert_invalid("ProbabilityOutcome", {"outcome": "over", "value": 1.01})
    assert_invalid("ProbabilityOutcome", {"outcome": "over", "value": -0.01})


def test_binary_and_categorical_probability_totals_are_checked() -> None:
    assert_probability_semantics({
        "kind": "binary",
        "outcomes": [{"outcome": "over", "value": 0.61}, {"outcome": "under", "value": 0.39}],
    })
    assert_probability_semantics({
        "kind": "categorical",
        "outcomes": [
            {"outcome": "home", "value": 0.45},
            {"outcome": "draw", "value": 0.25},
            {"outcome": "away", "value": 0.30},
        ],
    })
    with pytest.raises(AssertionError, match="outside tolerance"):
        assert_probability_semantics({
            "kind": "binary",
            "outcomes": [{"outcome": "over", "value": 0.61}, {"outcome": "under", "value": 0.38}],
        })
    with pytest.raises(AssertionError, match="exactly two"):
        assert_probability_semantics({
            "kind": "binary",
            "outcomes": [{"outcome": "over", "value": 0.5}],
        })


@pytest.mark.parametrize("non_finite", [float("nan"), float("inf"), float("-inf")])
def test_non_finite_probability_values_are_rejected(non_finite: float) -> None:
    with pytest.raises(AssertionError, match="finite numbers"):
        assert_probability_semantics({
            "kind": "binary",
            "outcomes": [{"outcome": "over", "value": non_finite}, {"outcome": "under", "value": 0.4}],
        })


def test_event_set_probabilities_may_overlap_and_need_definition() -> None:
    assert_probability_semantics({
        "kind": "event_set",
        "event_set_definition": "Named overlapping event probabilities",
        "outcomes": [{"outcome": "btts", "value": 0.62}, {"outcome": "over_2_5", "value": 0.57}],
    })
    with pytest.raises(AssertionError, match="explicit definition"):
        assert_probability_semantics({
            "kind": "event_set",
            "outcomes": [{"outcome": "btts", "value": 0.62}],
        })
