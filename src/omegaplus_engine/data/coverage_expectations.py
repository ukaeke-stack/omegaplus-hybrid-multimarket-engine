"""Configured minimum-coverage checks; never certify dataset completeness."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from omegaplus_engine.data.coverage import SeasonCoverage


@dataclass(frozen=True, slots=True)
class CoverageExpectation:
    competition: str
    season: str
    minimum_matches: int

    def __post_init__(self) -> None:
        if not self.competition.strip() or not self.season.strip():
            raise ValueError("competition and season are required")
        if self.minimum_matches < 1:
            raise ValueError("minimum_matches must be at least 1")


@dataclass(frozen=True, slots=True)
class CoverageCheck:
    competition: str
    season: str
    expected_minimum: int
    observed_matches: int
    status: str


def evaluate_coverage_expectations(
    observed: Iterable[SeasonCoverage],
    expectations: Iterable[CoverageExpectation],
) -> tuple[CoverageCheck, ...]:
    """Compare observed counts with explicit thresholds supplied by maintainers.

    A passing result means only that the configured count threshold was met.
    It does not prove that all fixtures, dates, or providers are represented.
    """
    observed_by_key = {
        (item.competition, item.season): item.match_count for item in observed
    }
    checks = []
    seen = set()
    for expected in expectations:
        key = (expected.competition, expected.season)
        if key in seen:
            raise ValueError(f"duplicate coverage expectation: {key}")
        seen.add(key)
        count = observed_by_key.get(key, 0)
        checks.append(CoverageCheck(
            competition=expected.competition,
            season=expected.season,
            expected_minimum=expected.minimum_matches,
            observed_matches=count,
            status="meets_minimum" if count >= expected.minimum_matches else "below_minimum",
        ))
    return tuple(checks)
