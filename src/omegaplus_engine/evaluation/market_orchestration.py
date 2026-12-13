"""Orchestrate one fixture prediction into independently gated market forecasts."""
from __future__ import annotations
import math
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime, timezone
from typing import Any

Calibration = Callable[[Sequence[float]], Sequence[float]]

def _aware_utc(value: datetime, field: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc)

def _distribution(values: Mapping[str, Any], labels: tuple[str, ...], field: str) -> dict[str, float]:
    if set(values) != set(labels):
        raise ValueError(f"{field} must contain exactly the market's declared outcomes")
    result = {}
    for label in labels:
        value = values[label]
        if isinstance(value, bool):
            raise ValueError(f"{field}[{label}] must be a finite probability")
        try:
            probability = float(value)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError(f"{field}[{label}] must be a finite probability") from exc
        if not math.isfinite(probability) or not 0 <= probability <= 1:
            raise ValueError(f"{field}[{label}] must be a finite probability in [0, 1]")
        result[label] = probability
    if not math.isclose(sum(result.values()), 1.0, rel_tol=0.0, abs_tol=1e-6):
        raise ValueError(f"{field} must sum to one")
    return result

def orchestrate_fixture_markets(*, fixture: Mapping[str, Any], generated_at_utc: datetime,
    predictor_result: Mapping[str, Any], market_contracts: Mapping[str, Mapping[str, str]],
    readiness_reports: Mapping[str, Mapping[str, Any]],
    calibrators: Mapping[str, Calibration] | None = None) -> dict[str, Any]:
    """Create one fixture bundle; emit only independently shadow-qualified markets.

    Contracts map outcome labels to predictor probability keys and must describe
    mutually exclusive exhaustive outcomes. Readiness and provenance assertions
    are caller-supplied and are not independently verified here.
    """
    if not isinstance(fixture, Mapping):
        raise TypeError("fixture must be a mapping")
    fixture_id = fixture.get("fixture_id")
    if not isinstance(fixture_id, str) or not fixture_id.strip():
        raise ValueError("fixture.fixture_id must be a non-empty string")
    for field in ("home_team", "away_team", "competition"):
        if not isinstance(fixture.get(field), str) or not fixture[field].strip():
            raise ValueError(f"fixture.{field} must be a non-empty string")
    generated = _aware_utc(generated_at_utc, "generated_at_utc")
    if not isinstance(predictor_result, Mapping) or not isinstance(predictor_result.get("probabilities"), Mapping):
        raise ValueError("predictor_result must contain a probabilities mapping")
    raw = predictor_result["probabilities"]
    if not isinstance(market_contracts, Mapping) or not market_contracts:
        raise ValueError("market_contracts must contain at least one market")
    if not isinstance(readiness_reports, Mapping):
        raise TypeError("readiness_reports must be a mapping")
    calibrators = calibrators or {}
    forecasts, withheld = {}, {}
    for market_id, contract in market_contracts.items():
        if not isinstance(market_id, str) or not market_id.strip():
            raise ValueError("market IDs must be non-empty strings")
        report = readiness_reports.get(market_id)
        if not isinstance(report, Mapping):
            withheld[market_id] = "missing readiness report"
            continue
        if report.get("readiness_status") != "shadow_candidate":
            withheld[market_id] = str(report.get("readiness_status", "unknown readiness status"))
            continue
        if report.get("production_approved") is not False:
            withheld[market_id] = "invalid readiness report: production_approved must remain false"
            continue
        if not isinstance(contract, Mapping) or len(contract) < 2:
            raise ValueError(f"market contract {market_id!r} must declare at least two outcomes")
        labels = tuple(contract.keys())
        if any(not isinstance(label, str) or not label.strip() for label in labels):
            raise ValueError(f"market contract {market_id!r} has invalid outcome labels")
        if len(set(contract.values())) != len(contract):
            raise ValueError(f"market contract {market_id!r} maps multiple outcomes to the same predictor key")
        if any(not isinstance(key, str) or not key.strip() for key in contract.values()):
            raise ValueError(f"market contract {market_id!r} has invalid probability keys")
        selected = {}
        for label, key in contract.items():
            if key not in raw:
                raise ValueError(f"predictor result is missing {key!r} for {market_id!r}")
            selected[label] = raw[key]
        original = _distribution(selected, labels, f"{market_id}.raw_probabilities")
        final = original
        applied = False
        calibrator = calibrators.get(market_id)
        if calibrator is not None:
            transformed = calibrator([original[label] for label in labels])
            if len(transformed) != len(labels):
                raise ValueError(f"calibrator for {market_id!r} returned the wrong outcome width")
            final = _distribution(dict(zip(labels, transformed)), labels, f"{market_id}.calibrated_probabilities")
            applied = True
        forecasts[market_id] = {
            "outcomes": list(labels), "raw_probabilities": original,
            "probabilities": final, "calibration_applied": applied,
            "readiness_status": "shadow_candidate", "production_eligible": False,
        }
    return {
        "fixture": {key: fixture[key] for key in ("fixture_id", "home_team", "away_team", "competition")},
        "generated_at_utc": generated.isoformat(),
        "model_metadata": dict(predictor_result.get("metadata", {})),
        "bundle_status": "shadow_forecasts_generated" if forecasts else "no_eligible_markets",
        "forecasts": forecasts, "withheld_markets": withheld,
        "production_approved": False,
        "limitations": [
            "Only markets already classified as shadow_candidate are emitted.",
            "Readiness reports and provenance are trusted caller inputs, not independently verified.",
            "Contracts must be mutually exclusive and exhaustive; overlapping event-set markets are excluded.",
            "No forecast is invented for probability keys missing from predictor output.",
        ],
    }


def orchestrate_model_fixture(*, fixture: Mapping[str, Any], eligible_history: Sequence[Any],
    generated_at_utc: datetime, model_name: str,
    market_contracts: Mapping[str, Mapping[str, str]],
    readiness_reports: Mapping[str, Mapping[str, Any]], rho: float = 0.0,
    dixon_coles_weight: float = 0.5,
    calibrators: Mapping[str, Calibration] | None = None) -> dict[str, Any]:
    """Run the existing model predictor on caller-filtered prior match records.

    The caller must prove that history is eligible at the fixture cutoff. This
    wrapper checks kickoff chronology but cannot establish public result
    availability; use strict walk-forward availability controls for backtests.
    """
    from omegaplus_engine.evaluation.model_predictors import make_model_predictor
    from omegaplus_engine.evaluation.walk_forward import FixtureContext

    cutoff = _aware_utc(fixture.get("kickoff_utc"), "fixture.kickoff_utc")
    if not eligible_history:
        raise ValueError("eligible_history must contain prior match records")
    for row in eligible_history:
        if _aware_utc(row.kickoff_utc, "history.kickoff_utc") >= cutoff:
            raise ValueError("eligible_history contains a match at or after prediction cutoff")
    context = FixtureContext(
        match_id=fixture["fixture_id"], kickoff_utc=cutoff,
        competition=fixture["competition"], home_team=fixture["home_team"],
        away_team=fixture["away_team"],
    )
    predictor = make_model_predictor(model_name, rho=rho, dixon_coles_weight=dixon_coles_weight)
    flat = predictor(tuple(eligible_history), context)
    probabilities = {key: value for key, value in flat.items() if not key.startswith("_")}
    metadata = {
        "model": flat.get("_model", model_name),
        "training_rows": flat.get("_training_rows"),
        "fit_cutoff_utc": str(flat.get("_fit_cutoff_utc")),
        "configuration": {"rho": rho, "dixon_coles_weight": dixon_coles_weight},
    }
    return orchestrate_fixture_markets(
        fixture=fixture, generated_at_utc=generated_at_utc,
        predictor_result={"probabilities": probabilities, "metadata": metadata},
        market_contracts=market_contracts, readiness_reports=readiness_reports,
        calibrators=calibrators,
    )
