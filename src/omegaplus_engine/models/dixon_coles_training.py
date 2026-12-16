"""Governed chronological fitting entry point for Dixon-Coles rho.

This wrapper consumes MODEL-06 inputs and delegates estimation to the existing
bounded rho fitter. Training requires an explicit runtime approval flag; this
module never authorizes evaluation, forecasting, or production.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from collections.abc import Mapping
from datetime import datetime, timezone
import math

from omegaplus_engine.data.source_registry import DataSource, require_source_permission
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
    training_fingerprint: str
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
    if not isinstance(inputs.training_match_ids, tuple) or len(inputs.training_match_ids) != len(rows):
        raise ValueError("training_match_ids must map every observation exactly once")
    if len(set(inputs.training_match_ids)) != len(inputs.training_match_ids) or any(not isinstance(x, str) or not x.strip() for x in inputs.training_match_ids):
        raise ValueError("training_match_ids must be unique non-empty IDs")
    if not isinstance(inputs.row_sources, Mapping) or set(inputs.row_sources) != set(inputs.training_match_ids):
        raise PermissionError("row_sources must identify exactly one approved source for every training observation")
    if any(not isinstance(x, str) or not x.strip() for x in inputs.row_sources.values()):
        raise PermissionError("every Dixon-Coles training observation must map to a non-empty source ID")
    if not isinstance(inputs.source_registry, Mapping):
        raise PermissionError("source_registry is required for Dixon-Coles fitting")
    for source_id in sorted(set(inputs.row_sources.values())):
        source = inputs.source_registry.get(source_id)
        if not isinstance(source, DataSource) or source.source_id != source_id:
            raise PermissionError(f"Dixon-Coles training source {source_id!r} is missing or mismatched in the source registry")
        require_source_permission(source, "model_training")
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

    training_payload = {
        "dataset_fingerprint": inputs.dataset_fingerprint,
        "readiness_audit_fingerprint": inputs.readiness_audit_fingerprint,
        "training_match_ids": list(inputs.training_match_ids),
        "row_sources": {key: inputs.row_sources[key] for key in sorted(inputs.row_sources)},
        "observations": [[row.kickoff_utc.astimezone(timezone.utc).isoformat(), row.home_goals,
                          row.away_goals, row.home_expected_goals, row.away_expected_goals]
                         for row in rows],
    }
    training_fingerprint = hashlib.sha256(json.dumps(
        training_payload, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")).hexdigest()
    return ChronologicalDixonColesFit(
        fit=fit,
        dataset_fingerprint=inputs.dataset_fingerprint,
        readiness_audit_fingerprint=inputs.readiness_audit_fingerprint,
        first_training_kickoff_utc=rows[0].kickoff_utc.astimezone(timezone.utc),
        last_training_kickoff_utc=rows[-1].kickoff_utc.astimezone(timezone.utc),
        training_fingerprint=training_fingerprint,
        training_authorized=True,
    )
