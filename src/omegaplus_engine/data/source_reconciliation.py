"""Independent-source reconciliation for canonical football match records.

Records are compared without trusting provider match IDs across systems. Exact
normalized competition/team/date keys are used; ambiguous candidate matches are
reported rather than silently paired. Date-only timestamps are never invented.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import timedelta, timezone
import re
import unicodedata
from typing import Iterable

from omegaplus_engine.data.schema_v2 import CanonicalMatchV2


def _norm(value: str) -> str:
    value = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "", value.casefold())


def _key(record: CanonicalMatchV2) -> tuple[str, str, str, str]:
    return (
        _norm(record.competition_id),
        record.match_date.isoformat(),
        _norm(record.home_team),
        _norm(record.away_team),
    )


@dataclass(frozen=True, slots=True)
class MatchDiscrepancy:
    kind: str
    key: tuple[str, str, str, str]
    sources: tuple[str, ...]
    details: str


@dataclass(frozen=True, slots=True)
class ReconciliationReport:
    reference_source: str
    compared_sources: tuple[str, ...]
    matched_fixture_groups: int
    discrepancies: tuple[MatchDiscrepancy, ...]
    duplicate_source_keys: tuple[tuple[str, tuple[str, str, str, str]], ...]
    uncomparable_date_only_groups: int

    @property
    def is_clean(self) -> bool:
        return not self.discrepancies and not self.duplicate_source_keys


def reconcile_independent_sources(
    records: Iterable[CanonicalMatchV2],
    *,
    reference_source: str,
    kickoff_tolerance: timedelta = timedelta(minutes=5),
) -> ReconciliationReport:
    """Compare at least two sources; emit explicit conflicts and missing rows."""
    if kickoff_tolerance < timedelta(0):
        raise ValueError("kickoff_tolerance cannot be negative")
    grouped: dict[str, dict[tuple[str, str, str, str], list[CanonicalMatchV2]]] = defaultdict(
        lambda: defaultdict(list)
    )
    for record in records:
        grouped[record.source][_key(record)].append(record)
    sources = tuple(sorted(grouped))
    if len(sources) < 2:
        raise ValueError("independent reconciliation requires at least two sources")
    if reference_source not in grouped:
        raise ValueError("reference_source has no records")
    duplicates = tuple(sorted(
        (source, key)
        for source, by_key in grouped.items()
        for key, rows in by_key.items() if len(rows) > 1
    ))
    discrepancies: list[MatchDiscrepancy] = []
    reference = grouped[reference_source]
    matched = 0
    uncomparable = 0
    all_keys = set().union(*(set(value) for value in grouped.values()))
    for key in sorted(all_keys):
        present = {source: grouped[source].get(key, []) for source in sources}
        present = {source: rows for source, rows in present.items() if rows}
        if key not in reference:
            discrepancies.append(MatchDiscrepancy(
                "reference_missing_fixture", key, tuple(sorted(present)),
                "Fixture appears in non-reference source(s), not the selected reference.",
            ))
            continue
        if len(present) == len(sources):
            matched += 1
        else:
            missing = tuple(source for source in sources if source not in present)
            discrepancies.append(MatchDiscrepancy(
                "missing_fixture", key, missing,
                f"Fixture absent from source(s): {', '.join(missing)}",
            ))
        if any(len(rows) > 1 for rows in present.values()):
            discrepancies.append(MatchDiscrepancy(
                "duplicate_fixture", key, tuple(sorted(present)),
                "One or more sources contain duplicate normalized fixture keys.",
            ))
            continue
        rows = [values[0] for values in present.values()]
        score_pairs = {(row.home_goals, row.away_goals) for row in rows}
        if len(score_pairs) > 1:
            discrepancies.append(MatchDiscrepancy(
                "score_mismatch", key, tuple(sorted(present)),
                f"Conflicting full-time scores: {sorted(score_pairs)}",
            ))
        timestamps = [
            row.kickoff_utc.astimezone(timezone.utc)
            for row in rows if row.kickoff_utc is not None
        ]
        if len(timestamps) >= 2 and max(timestamps) - min(timestamps) > kickoff_tolerance:
            discrepancies.append(MatchDiscrepancy(
                "kickoff_mismatch", key, tuple(sorted(present)),
                f"Kickoff spread {max(timestamps) - min(timestamps)} exceeds {kickoff_tolerance}.",
            ))
        if len(rows) >= 2 and any(row.kickoff_utc is None for row in rows):
            uncomparable += 1
    return ReconciliationReport(
        reference_source=reference_source,
        compared_sources=sources,
        matched_fixture_groups=matched,
        discrepancies=tuple(discrepancies),
        duplicate_source_keys=duplicates,
        uncomparable_date_only_groups=uncomparable,
    )
