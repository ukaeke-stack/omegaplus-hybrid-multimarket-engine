"""Autonomous strategy research primitives.

Candidate discovery is deliberately separated from production model promotion.
"""

from omegaplus_engine.strategy.contracts import ExperimentManifest, FoldComparison, StrategyCandidate
from omegaplus_engine.strategy.approved_evidence import ApprovedEvidenceManifest, build_approved_evidence_manifest
from omegaplus_engine.strategy.execution_gateway import ResearchExecutionPermit, authorize_approved_research_execution
from omegaplus_engine.strategy.research_executor import ResearchExecutionLedger, ResearchRunReceipt, execute_approved_research_replay, review_interrupted_research_run
from omegaplus_engine.strategy.generator import generate_candidates
from omegaplus_engine.strategy.registry import ExperimentRegistry
from omegaplus_engine.strategy.health import ChampionHealthMonitor, ChampionHealthPolicy, ChampionHealthWindow
from omegaplus_engine.strategy.health_runtime import evaluate_active_champion_health_window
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
from omegaplus_engine.strategy.workflow import generate_and_evaluate_registered_cohort, run_registered_candidate_cohort
from omegaplus_engine.strategy.promotion import (
    IndependentValidationEvidence, PromotionPolicy, ProspectiveShadowEvidence,
    assess_promotion_eligibility,
)
from omegaplus_engine.strategy.evaluation import (
    EvaluationFold, evaluate_candidate_cohort, evaluate_rolling_origin,
)

__all__ = [
    "ApprovedEvidenceManifest", "build_approved_evidence_manifest", "ResearchExecutionPermit", "authorize_approved_research_execution", "ResearchExecutionLedger", "ResearchRunReceipt", "execute_approved_research_replay", "review_interrupted_research_run", "AutoPromotionAuthorization", "ChampionHealthMonitor", "ChampionHealthPolicy", "ChampionHealthWindow", "ChampionRegistry", "DecayedGoalRateModel", "EvaluationFold", "ExperimentManifest", "ExperimentRegistry", "FoldComparison",
    "StrategyCandidate", "IndependentValidationEvidence", "PromotionPolicy",
    "evaluate_registered_cohort", "evaluate_registered_experiment", "run_champion_shadow_forecast", "generate_and_evaluate_registered_cohort", "run_registered_candidate_cohort",
    "FixturePartitionManifest", "assess_registered_promotion_eligibility_with_partitions",
    "ProspectiveShadowEvidence", "assess_promotion_eligibility",
    "evaluate_candidate_cohort", "evaluate_rolling_origin",
    "fit_decayed_goal_rate_model", "generate_candidates",
    "run_strategy_candidate", "run_candidate_shadow_forecast", "run_active_champion_health_shadow_forecast", "ShadowForecastLedger", "evaluate_active_champion_health_window",
]

from omegaplus_engine.strategy.runner import (
    DecayedGoalRateModel,
    fit_decayed_goal_rate_model,
    run_strategy_candidate,
)
