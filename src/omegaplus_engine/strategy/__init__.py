"""Autonomous strategy research primitives.

Candidate discovery is deliberately separated from production model promotion.
"""

from omegaplus_engine.strategy.contracts import ExperimentManifest, FoldComparison, StrategyCandidate
from omegaplus_engine.strategy.research_cycle_journal import ResearchCycleJournal
from omegaplus_engine.strategy.research_job_queue import ResearchJobQueue
from omegaplus_engine.strategy.research_job_worker import run_research_job_batch
from omegaplus_engine.strategy.approved_hypothesis_jobs import (
    bind_approved_hypothesis_executor, enqueue_approved_hypothesis_job,
)
from omegaplus_engine.strategy.review_service import (
    AuthenticatedReviewer, HypothesisReviewService,
    ReviewerAuthenticationError, ReviewerAuthorizationError,
)
from omegaplus_engine.strategy.generator import generate_candidates, generate_refined_candidates
from omegaplus_engine.strategy.registry import ExperimentRegistry
from omegaplus_engine.strategy.health import ChampionHealthMonitor, ChampionHealthPolicy, ChampionHealthWindow
from omegaplus_engine.strategy.runtime import (
    run_active_champion_health_shadow_forecast,
    run_candidate_shadow_forecast,
    run_champion_shadow_forecast,
)
from omegaplus_engine.strategy.shadow import ShadowForecastLedger
from omegaplus_engine.strategy.champion import AutoPromotionAuthorization, ChampionRegistry
from omegaplus_engine.strategy.experiment import evaluate_registered_cohort, evaluate_registered_experiment
from omegaplus_engine.strategy.evidence_partition import (
    FixturePartitionManifest, assess_registered_promotion_eligibility_with_partitions,
)
from omegaplus_engine.strategy.workflow import (
    generate_and_evaluate_registered_cohort, run_registered_candidate_cohort,
    generate_refined_candidates_from_registered_cohort,
)
from omegaplus_engine.strategy.promotion import (
    IndependentValidationEvidence, PromotionPolicy, ProspectiveShadowEvidence,
    assess_promotion_eligibility,
)
from omegaplus_engine.strategy.evaluation import (
    EvaluationFold, evaluate_candidate_cohort, evaluate_rolling_origin,
)

__all__ = [
    "bind_approved_hypothesis_executor", "enqueue_approved_hypothesis_job",
    "AuthenticatedReviewer", "HypothesisReviewService",
    "ReviewerAuthenticationError", "ReviewerAuthorizationError",
    "run_research_job_batch", "ResearchJobQueue", "ResearchCycleJournal", "AutoPromotionAuthorization", "ChampionHealthMonitor", "ChampionHealthPolicy", "ChampionHealthWindow", "ChampionRegistry", "DecayedGoalRateModel", "EvaluationFold", "ExperimentManifest", "ExperimentRegistry", "FoldComparison",
    "StrategyCandidate", "IndependentValidationEvidence", "PromotionPolicy",
    "generate_refined_candidates_from_registered_cohort",
    "evaluate_registered_cohort", "evaluate_registered_experiment", "run_champion_shadow_forecast", "generate_and_evaluate_registered_cohort", "run_registered_candidate_cohort",
    "FixturePartitionManifest", "assess_registered_promotion_eligibility_with_partitions",
    "ProspectiveShadowEvidence", "assess_promotion_eligibility",
    "evaluate_candidate_cohort", "evaluate_rolling_origin",
    "fit_decayed_goal_rate_model", "generate_candidates", "generate_refined_candidates",
    "run_strategy_candidate", "run_candidate_shadow_forecast", "run_active_champion_health_shadow_forecast", "ShadowForecastLedger",
]

from omegaplus_engine.strategy.runner import (
    DecayedGoalRateModel,
    fit_decayed_goal_rate_model,
    run_strategy_candidate,
)
