"""Evidence-gated strategy research contracts and workflows."""

from .contracts import (
    ExperimentManifest,
    FoldResult,
    PromotionDecision,
    StrategyDefinition,
    TemporalFold,
    build_experiment_id,
)

__all__ = [
    "ExperimentManifest",
    "FoldResult",
    "PromotionDecision",
    "StrategyDefinition",
    "TemporalFold",
    "build_experiment_id",
]
