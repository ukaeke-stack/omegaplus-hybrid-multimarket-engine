"""Autonomous strategy research primitives.

Candidate discovery is deliberately separated from production model promotion.
"""

from omegaplus_engine.strategy.contracts import ExperimentManifest, FoldComparison, StrategyCandidate
from omegaplus_engine.strategy.generator import generate_candidates
from omegaplus_engine.strategy.registry import ExperimentRegistry

__all__ = ["ExperimentManifest", "ExperimentRegistry", "FoldComparison", "StrategyCandidate", "generate_candidates"]
