"""Autonomous strategy research primitives.

Candidate discovery is deliberately separated from production model promotion.
"""

from omegaplus_engine.strategy.contracts import ExperimentManifest, FoldComparison, StrategyCandidate
from omegaplus_engine.strategy.generator import generate_candidates
from omegaplus_engine.strategy.registry import ExperimentRegistry
from omegaplus_engine.strategy.promotion import PromotionGatePolicy, assess_promotion_evidence
from omegaplus_engine.strategy.evaluation import (
    EvaluationFold, evaluate_candidate_cohort, evaluate_rolling_origin,
)

__all__ = [
    "DecayedGoalRateModel", "EvaluationFold", "PromotionGatePolicy", "ExperimentManifest", "ExperimentRegistry", "FoldComparison",
    "StrategyCandidate", "assess_promotion_evidence", "evaluate_candidate_cohort", "evaluate_rolling_origin",
    "fit_decayed_goal_rate_model", "generate_candidates",
    "run_strategy_candidate",
]

from omegaplus_engine.strategy.runner import (
    DecayedGoalRateModel,
    fit_decayed_goal_rate_model,
    run_strategy_candidate,
)
