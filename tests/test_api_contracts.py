"""Consumer/provider contract checks for the proposed OMEGAPLUS API.

These tests validate consumer requests and provider response fixtures against OpenAPI.
They do not call a server: no provider endpoint exists yet.
"""
from pathlib import Path

import pytest
import yaml
from jsonschema import Draft7Validator, FormatChecker, RefResolver
from openapi_spec_validator import validate_spec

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


def test_openapi_document_is_valid() -> None:
    validate_spec(SPEC)


# Consumer contract: request body shape and prohibited client-owned prediction fields.
def test_consumer_forecast_request_is_valid() -> None:
    assert_valid("ForecastRequest", {
        "fixture_id": "fixture_opaque",
        "market_id": "over_2_5",
        "requested_at": "2026-12-14T10:10:00Z",
        "forecast_cutoff_utc": "2026-12-14T10:05:00+00:00",
        "purpose": "research",
    })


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
    assert_valid("ForecastResult", {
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
    })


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
