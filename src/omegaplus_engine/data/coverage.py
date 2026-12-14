"""Competition-season and monthly coverage summaries for historical datasets.

Season labels are derived from kickoff month and an explicitly configured
season start month. Monthly gaps are review flags, not proof of missing data:
many competitions have planned off-season breaks.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import datetime

from omegaplus_engine.data.ingest import MatchRecord


@dataclass(frozen=True, slots=True)
class SeasonCoverage:
    competition: str
    season: str
    match_count: int
    source_counts: dict[str, int]
    first_kickoff: datetime
    last_kickoff: datetime


@dataclass(frozen=True, slots=True)
class CompetitionMonthCoverage:
    competition: str
    month: str
    match_count: int


@dataclass(frozen=True, slots=True)
class CompetitionCoverageSummary:
    competition: str
    first_month: str
    last_month: str
    observed_months: int
    expected_months: int
    missing_months: tuple[str, ...]
    match_count: int

    @property
    def month_coverage_rate(self) -> float:
        return self.observed_months / self.expected_months


@dataclass(frozen=True, slots=True)
class DatasetCoverageReport:
    row_count: int
    month_buckets: tuple[CompetitionMonthCoverage, ...]
    competitions: tuple[CompetitionCoverageSummary, ...]

    @property
    def missing_month_count(self) -> int:
        return sum(len(item.missing_months) for item in self.competitions)


def season_label(kickoff: datetime, season_start_month: int = 7) -> str:
    """Return a stable YYYY-YY season label for a configured start month."""
    if not 1 <= season_start_month <= 12:
        raise ValueError("season_start_month must be between 1 and 12")
    start_year = kickoff.year if kickoff.month >= season_start_month else kickoff.year - 1
    return f"{start_year}-{(start_year + 1) % 100:02d}"


def summarize_season_coverage(
    records: list[MatchRecord], season_start_month: int = 7
) -> tuple[SeasonCoverage, ...]:
    """Summarize observed coverage by competition and season."""
    groups: dict[tuple[str, str], list[MatchRecord]] = {}
    for record in records:
        key = (record.competition, season_label(record.kickoff_utc, season_start_month))
        groups.setdefault(key, []).append(record)

    summaries = []
    for (competition, season), group in sorted(groups.items()):
        summaries.append(
            SeasonCoverage(
                competition=competition,
                season=season,
                match_count=len(group),
                source_counts=dict(sorted(Counter(r.source for r in group).items())),
                first_kickoff=min(r.kickoff_utc for r in group),
                last_kickoff=max(r.kickoff_utc for r in group),
            )
        )
    return tuple(summaries)


def _month_index(value: datetime) -> int:
    return value.year * 12 + value.month - 1


def _month_label(index: int) -> str:
    year, month_zero_based = divmod(index, 12)
    return f"{year:04d}-{month_zero_based + 1:02d}"


def audit_monthly_coverage(records: list[MatchRecord]) -> DatasetCoverageReport:
    """Return per-competition monthly counts and gaps between observed endpoints.

    Months before a competition's first record and after its last record are
    outside the measurable window. A gap is a prompt for source/season review,
    not an assertion that the competition should have played in that month.
    """
    counts: Counter[tuple[str, str]] = Counter()
    bounds: dict[str, tuple[int, int]] = {}
    for record in records:
        month_index = _month_index(record.kickoff_utc)
        month = _month_label(month_index)
        counts[(record.competition, month)] += 1
        current = bounds.get(record.competition)
        if current is None:
            bounds[record.competition] = (month_index, month_index)
        else:
            bounds[record.competition] = (
                min(current[0], month_index), max(current[1], month_index)
            )

    buckets = tuple(
        CompetitionMonthCoverage(competition, month, count)
        for (competition, month), count in sorted(counts.items())
    )

    summaries: list[CompetitionCoverageSummary] = []
    for competition, (first, last) in sorted(bounds.items()):
        expected = range(first, last + 1)
        observed = {
            year * 12 + month - 1
            for comp, label in counts
            if comp == competition
            for year, month in [(int(label[:4]), int(label[5:7]))]
        }
        missing = tuple(_month_label(index) for index in expected if index not in observed)
        summaries.append(
            CompetitionCoverageSummary(
                competition=competition,
                first_month=_month_label(first),
                last_month=_month_label(last),
                observed_months=len(observed),
                expected_months=last - first + 1,
                missing_months=missing,
                match_count=sum(
                    count for (comp, _), count in counts.items() if comp == competition
                ),
            )
        )

    return DatasetCoverageReport(
        row_count=sum(counts.values()),
        month_buckets=buckets,
        competitions=tuple(summaries),
    )
