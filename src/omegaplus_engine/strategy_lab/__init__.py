"""Evidence-gated strategy research contracts and workflows."""

from .contracts import (
    ExperimentManifest,
    ExperimentState,
    FoldResult,
    PromotionDecision,
    StrategyCandidate,
)
from .registry import ExperimentRegistry, RegistryConflictError

__all__ = [
    "ExperimentManifest",
    "ExperimentState",
    "ExperimentRegistry",
    "FoldResult",
    "PromotionDecision",
    "RegistryConflictError",
    "StrategyCandidate",
]
