"""Governed candidate fitting over MODEL-06 Dixon-Coles observations.

This stage fits rho only. Team attack/defence fitting is not identifiable from
the current MODEL-06 observation schema, which contains rates but no team IDs.
The artifact is research-only and never authorizes forecast or production use.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
from math import isfinite

from omegaplus_engine.labels.dixon_coles_training_inputs import GovernedDixonColesTrainingInputs
from omegaplus_engine.models.dixon_coles_fit import DixonColesRhoFit, fit_dixon_coles_rho


@dataclass(frozen=True, slots=True)
class GovernedDixonColesFitArtifact:
    """Immutable, provenance-linked candidate fit; not a production model."""
    rho_fit: DixonColesRhoFit
    dataset_fingerprint: str
    readiness_audit_fingerprint: str
    fit_cutoff_utc: datetime
    source_example_count: int
    market_scope: str
    artifact_fingerprint: str
    fit_stage: str = "candidate_only"
    team_strengths_fitted: bool = False
    evaluation_authorized: bool = False
    forecasting_authorized: bool = False
    production_authorized: bool = False


def _utc(value: datetime, field: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc)


def fit_governed_dixon_coles_candidate(inputs: GovernedDixonColesTrainingInputs, *,
                                        fit_cutoff_utc: datetime, minimum_rows: int = 100,
                                        tolerance: float = 1e-8,
                                        max_iterations: int = 256) -> GovernedDixonColesFitArtifact:
    """Fit rho from MODEL-06 training observations and emit a candidate artifact."""
    if not isinstance(inputs, GovernedDixonColesTrainingInputs):
        raise ValueError("inputs must be governed MODEL-06 training inputs")
    cutoff = _utc(fit_cutoff_utc, "fit_cutoff_utc")
    if cutoff != _utc(inputs.fit_cutoff_utc, "inputs.fit_cutoff_utc"):
        raise ValueError("fit cutoff does not match MODEL-06 input cutoff")
    if inputs.market_scope != "over_2_5":
        raise ValueError("candidate fit must remain scoped to Over 2.5")
    if inputs.training_authorized or inputs.evaluation_authorized:
        raise ValueError("MODEL-06 input authorization flags are inconsistent")
    if not inputs.observations:
        raise ValueError("MODEL-06 training observations are empty")
    if inputs.source_example_count != len(inputs.observations):
        raise ValueError("MODEL-06 source example count does not match observations")
    rho_fit = fit_dixon_coles_rho(inputs.observations, fit_cutoff_utc=cutoff,
                                  minimum_rows=minimum_rows, tolerance=tolerance,
                                  max_iterations=max_iterations)
    if not rho_fit.converged:
        raise ArithmeticError("Dixon-Coles rho optimizer did not converge")
    if not isfinite(rho_fit.rho) or not isfinite(rho_fit.log_likelihood):
        raise ArithmeticError("Dixon-Coles candidate fit contains non-finite parameters")
    payload = {
        "schema": "omegaplus-governed-dixon-coles-fit-artifact-v1",
        "rho": rho_fit.rho, "log_likelihood": rho_fit.log_likelihood,
        "training_rows": rho_fit.training_rows, "fit_cutoff_utc": cutoff.isoformat(),
        "rho_lower_bound": rho_fit.rho_lower_bound,
        "rho_upper_bound": rho_fit.rho_upper_bound, "iterations": rho_fit.iterations,
        "method": rho_fit.method, "dataset_fingerprint": inputs.dataset_fingerprint,
        "readiness_audit_fingerprint": inputs.readiness_audit_fingerprint,
        "source_example_count": inputs.source_example_count,
        "market_scope": inputs.market_scope, "fit_stage": "candidate_only",
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    fingerprint = hashlib.sha256(encoded).hexdigest()
    return GovernedDixonColesFitArtifact(
        rho_fit=rho_fit, dataset_fingerprint=inputs.dataset_fingerprint,
        readiness_audit_fingerprint=inputs.readiness_audit_fingerprint,
        fit_cutoff_utc=cutoff, source_example_count=inputs.source_example_count,
        market_scope=inputs.market_scope, artifact_fingerprint=fingerprint,
    )