"""Result-ledger-backed adapter for fitting the expected-goals baseline."""
from __future__ import annotations
from dataclasses import dataclass
from datetime import datetime
from omegaplus_engine.data.availability_dataset import AvailableTrainingHistory, build_available_training_history
from omegaplus_engine.data.result_versions import ResultVersion
from omegaplus_engine.data.schema_v2 import CanonicalMatchV2
from omegaplus_engine.data.team_mapping import TeamMapping
from omegaplus_engine.models.expected_goals import ExpectedGoalsModel, fit_expected_goals_model

@dataclass(frozen=True, slots=True)
class AvailableExpectedGoalsFit:
    """Fitted model plus an auditable account of source-row exclusions."""
    model: ExpectedGoalsModel
    history: AvailableTrainingHistory

def fit_available_expected_goals_model(
    records: tuple[CanonicalMatchV2, ...] | list[CanonicalMatchV2],
    result_versions: tuple[ResultVersion, ...] | list[ResultVersion],
    *,
    fit_cutoff_utc: datetime,
    prior_strength: float = 8.0,
    team_mapping: TeamMapping | None = None,
) -> AvailableExpectedGoalsFit:
    """Fit only on final results known strictly before the fit cutoff.

    The adapter and estimator share the exact cutoff. Goals come exclusively
    from immutable final result revisions; canonical scores are never fallback
    labels. Exclusion counters are returned for audit and coverage review.
    """
    history = build_available_training_history(
        records, result_versions,
        training_as_of_utc=fit_cutoff_utc,
        team_mapping=team_mapping,
    )
    model = fit_expected_goals_model(
        history.records,
        fit_cutoff_utc=fit_cutoff_utc,
        prior_strength=prior_strength,
    )
    return AvailableExpectedGoalsFit(model=model, history=history)
