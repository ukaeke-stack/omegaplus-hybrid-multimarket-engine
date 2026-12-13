"""Build held-out Over 2.5 outcomes from the immutable result ledger."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Sequence

from omegaplus_engine.data.result_versions import ResultVersion, ResultVersionIndex
from omegaplus_engine.data.schema_v2 import CanonicalMatchV2
from omegaplus_engine.validation.walk_forward import HistoricalOver25Outcome


@dataclass(frozen=True, slots=True)
class Over25OutcomeBuild:
    outcomes: tuple[HistoricalOver25Outcome, ...]
    input_fixtures: int
    date_only_excluded: int
    missing_or_provisional_excluded: int
    void_excluded: int


def build_historical_over25_outcomes(
    records: Sequence[CanonicalMatchV2],
    result_versions: Sequence[ResultVersion],
) -> Over25OutcomeBuild:
    """Build labels from the latest observed revision for each exact provider.

    A later provisional or void revision prevents an older final score from
    being treated as settled. Engine-recorded time is preserved as availability.
    This function does not reconcile competing providers.
    """
    if len({row.match_id for row in records}) != len(records):
        raise ValueError("duplicate canonical match_id values are not allowed")
    index = ResultVersionIndex(result_versions)
    latest_cutoff = datetime.max.replace(tzinfo=timezone.utc)
    outcomes: list[HistoricalOver25Outcome] = []
    date_only = unsettled = void = 0

    for fixture in records:
        if fixture.date_precision != "timestamp" or fixture.kickoff_utc is None:
            date_only += 1
            continue
        result = index.as_of(
            match_id=fixture.match_id,
            source=fixture.source,
            as_of_utc=latest_cutoff,
        )
        if result is None or result.status == "provisional":
            unsettled += 1
            continue
        if result.status == "void":
            void += 1
            continue
        outcomes.append(HistoricalOver25Outcome(
            match_id=fixture.match_id,
            kickoff_utc=fixture.kickoff_utc.astimezone(timezone.utc),
            result_available_at_utc=result.recorded_at_utc,
            over_2_5=(result.home_goals + result.away_goals >= 3),
        ))

    outcomes.sort(key=lambda row: (row.kickoff_utc, row.match_id))
    return Over25OutcomeBuild(
        outcomes=tuple(outcomes),
        input_fixtures=len(records),
        date_only_excluded=date_only,
        missing_or_provisional_excluded=unsettled,
        void_excluded=void,
    )
