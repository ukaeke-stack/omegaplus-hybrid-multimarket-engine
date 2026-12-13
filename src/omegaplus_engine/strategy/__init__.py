"""Autonomous strategy research primitives.

Candidate discovery is deliberately separated from production model promotion.
"""

from omegaplus_engine.strategy.contracts import ExperimentManifest, StrategyCandidate
from omegaplus_engine.strategy.generator import generate_candidates
from omegaplus_engine.strategy.registry import ExperimentRegistry\nfrom omegaplus_engine.strategy.evaluation import (\n    EvaluationFold, evaluate_candidate_cohort, evaluate_rolling_origin,\n)

__all__ = [
    "DecayedGoalRateModel", "EvaluationFold", "ExperimentManifest", "ExperimentRegistry",
    "StrategyCandidate", "evaluate_candidate_cohort", "evaluate_rolling_origin",\n    "fit_decayed_goal_rate_model", "generate_candidates",
    "run_strategy_candidate",
]

from omegaplus_engine.strategy.runner import (
    DecayedGoalRateModel,
    fit_decayed_goal_rate_model,
    run_strategy_candidate,
)
