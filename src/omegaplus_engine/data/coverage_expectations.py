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
        if not isinstance(self.competition, str) or not self.competition.strip():
            raise ValueError("competition must be a non-empty string")
        if not isinstance(self.season, str) or not self.season.strip():
            raise ValueError("season must be a non-empty string")
        if (
            isinstance(self.minimum_matches, bool)
            or not isinstance(self.minimum_matches, int)
            or self.minimum_matches < 1
        ):
            raise ValueError("minimum_matches must be a positive integer")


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

    Duplicate observed strata are rejected rather than silently overwritten.
    A passing result means only that the configured count threshold was met;
    it does not prove that all fixtures, dates, or providers are represented.
    """
    observed_by_key: dict[tuple[str, str], int] = {}
    for index, item in enumerate(observed):
        if not isinstance(item, SeasonCoverage):
            raise ValueError(f"observed[{index}] must be a SeasonCoverage")
        key = (item.competition, item.season)
        if key in observed_by_key:
            raise ValueError(f"duplicate observed coverage stratum: {key}")
        if (
            isinstance(item.match_count, bool)
            or not isinstance(item.match_count, int)
            or item.match_count < 0
        ):
            raise ValueError(f"observed[{index}].match_count must be a non-negative integer")
        observed_by_key[key] = item.match_count

    checks = []
    seen: set[tuple[str, str]] = set()
    for index, expected in enumerate(expectations):
        if not isinstance(expected, CoverageExpectation):
            raise ValueError(f"expectations[{index}] must be a CoverageExpectation")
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
