"""Governed chronological fitting entry point for Dixon-Coles rho.

This wrapper consumes MODEL-06 inputs and delegates estimation to the existing
bounded rho fitter. Training requires an explicit runtime approval flag; this
module never authorizes evaluation, forecasting, or production.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import math

from omegaplus_engine.labels.dixon_coles_training_inputs import (
    GovernedDixonColesTrainingInputs,
)
from omegaplus_engine.models.dixon_coles_fit import (
    DixonColesRhoFit,
    fit_dixon_coles_rho,
)


@dataclass(frozen=True, slots=True)
class ChronologicalDixonColesFit:
    fit: DixonColesRhoFit
    dataset_fingerprint: str
    readiness_audit_fingerprint: str
    first_training_kickoff_utc: datetime
    last_training_kickoff_utc: datetime
    training_authorized: bool
    evaluation_authorized: bool = False
    forecasting_authorized: bool = False
    production_authorized: bool = False


def fit_governed_dixon_coles(
    inputs: GovernedDixonColesTrainingInputs,
    *,
    training_authorized: bool = False,
    minimum_rows: int = 100,
    tolerance: float = 1e-8,
    max_iterations: int = 256,
) -> ChronologicalDixonColesFit:
    """Fit rho from the governed training partition only.

    The explicit approval flag defaults to false. Input rows must already be
    chronological, strictly precede the governed cutoff, and meet the sample
    threshold. No validation/test data is accepted by this API.
    """
    if not isinstance(inputs, GovernedDixonColesTrainingInputs):
        raise ValueError("inputs must be MODEL-06 governed training inputs")
    if training_authorized is not True:
        raise PermissionError("explicit training_authorized=True approval is required")
    if inputs.market_scope != "over_2_5":
        raise ValueError("MODEL-07 remains scoped to Over 2.5")
    if inputs.evaluation_authorized or inputs.forecasting_authorized or inputs.production_authorized:
        raise ValueError("MODEL-06 inputs contain an unexpected downstream authorization")
    cutoff = inputs.fit_cutoff_utc
    if cutoff.tzinfo is None or cutoff.utcoffset() is None:
        raise ValueError("governed fit cutoff must be timezone-aware")
    cutoff = cutoff.astimezone(timezone.utc)

    rows = tuple(inputs.observations)
    if len(rows) != inputs.source_example_count:
        raise ValueError("governed observation count does not match source example count")
    if len(rows) < minimum_rows:
        raise ValueError(f"at least {minimum_rows} governed training observations are required")

    previous: datetime | None = None
    for index, row in enumerate(rows):
        kickoff = row.kickoff_utc
        if kickoff.tzinfo is None or kickoff.utcoffset() is None:
            raise ValueError(f"training observation {index} has a naive kickoff")
        kickoff = kickoff.astimezone(timezone.utc)
        if kickoff >= cutoff:
            raise ValueError("training observation is not strictly before governed fit cutoff")
        if previous is not None and kickoff < previous:
            raise ValueError("governed training observations must be chronologically ordered")
        previous = kickoff

    fit = fit_dixon_coles_rho(
        rows,
        fit_cutoff_utc=cutoff,
        minimum_rows=minimum_rows,
        tolerance=tolerance,
        max_iterations=max_iterations,
    )
    if not fit.converged:
        raise ArithmeticError("Dixon-Coles rho optimizer did not converge")
    if not math.isfinite(fit.rho) or not math.isfinite(fit.log_likelihood):
        raise ArithmeticError("Dixon-Coles fit returned non-finite diagnostics")

    return ChronologicalDixonColesFit(
        fit=fit,
        dataset_fingerprint=inputs.dataset_fingerprint,
        readiness_audit_fingerprint=inputs.readiness_audit_fingerprint,
        first_training_kickoff_utc=rows[0].kickoff_utc.astimezone(timezone.utc),
        last_training_kickoff_utc=rows[-1].kickoff_utc.astimezone(timezone.utc),
        training_authorized=True,
    )
