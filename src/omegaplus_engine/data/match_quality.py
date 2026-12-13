"""Deterministic quality audit for canonical historical match records.

The audit flags cross-file duplicate candidates and conflicting source records.
It does not merge records, choose a winning source, or repair data.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import timezone
from typing import Iterable

from omegaplus_engine.data.ingest import MatchRecord


def _record_signature(row: MatchRecord) -> tuple[object, ...]:
    return (
        row.kickoff_utc.astimezone(timezone.utc),
        row.competition,
        row.home_team,
        row.away_team,
        row.home_goals,
        row.away_goals,
    )


def build_match_quality_report(records: Iterable[MatchRecord]) -> dict:
    """Summarize coverage and flag duplicate/conflicting records without mutation.

    Natural-match candidates use exact UTC kickoff, competition and ordered
    team labels. A candidate group with different scores is a source conflict.
    Source record IDs are not assumed globally unique; source + match_id is
    used to detect repeated provider records.
    """
    rows = tuple(records)
    if not rows:
        raise ValueError("records must not be empty")
    if any(not isinstance(row, MatchRecord) for row in rows):
        raise TypeError("records must contain MatchRecord values")

    natural_groups: dict[tuple[object, ...], list[MatchRecord]] = defaultdict(list)
    source_ids: dict[tuple[str, str], list[MatchRecord]] = defaultdict(list)
    canonical_ids: dict[str, list[MatchRecord]] = defaultdict(list)
    for row in rows:
        natural_groups[(
            row.kickoff_utc.astimezone(timezone.utc),
            row.competition,
            row.home_team,
            row.away_team,
        )].append(row)
        source_ids[(row.source, row.match_id)].append(row)
        canonical_ids[row.match_id].append(row)

    duplicate_candidates = []
    score_conflicts = []
    for key, group in sorted(natural_groups.items(), key=lambda item: tuple(str(x) for x in item[0])):
        if len(group) < 2:
            continue
        ids = sorted(row.match_id for row in group)
        sources = sorted({row.source for row in group})
        item = {
            "kickoff_utc": key[0].isoformat(),
            "competition": key[1],
            "home_team": key[2],
            "away_team": key[3],
            "match_ids": ids,
            "sources": sources,
            "record_count": len(group),
        }
        duplicate_candidates.append(item)
        scores = {(row.home_goals, row.away_goals) for row in group}
        if len(scores) > 1:
            score_conflicts.append({
                **item,
                "reported_scores": sorted(
                    {f"{home}-{away}" for home, away in scores}
                ),
            })

    repeated_source_records = [
        {"source": source, "match_id": match_id, "record_count": len(group)}
        for (source, match_id), group in sorted(source_ids.items())
        if len(group) > 1
    ]
    canonical_id_conflicts = []
    for match_id, group in sorted(canonical_ids.items()):
        signatures = {_record_signature(row) for row in group}
        if len(signatures) > 1:
            canonical_id_conflicts.append({
                "match_id": match_id,
                "record_count": len(group),
                "sources": sorted({row.source for row in group}),
            })

    by_competition: dict[str, int] = defaultdict(int)
    by_source: dict[str, int] = defaultdict(int)
    for row in rows:
        by_competition[row.competition] += 1
        by_source[row.source] += 1

    kickoffs = [row.kickoff_utc.astimezone(timezone.utc) for row in rows]
    return {
        "record_count": len(rows),
        "distinct_match_ids": len(canonical_ids),
        "kickoff_coverage": {
            "earliest_utc": min(kickoffs).isoformat(),
            "latest_utc": max(kickoffs).isoformat(),
        },
        "records_by_competition": dict(sorted(by_competition.items())),
        "records_by_source": dict(sorted(by_source.items())),
        "duplicate_candidate_groups": duplicate_candidates,
        "score_conflict_groups": score_conflicts,
        "repeated_source_records": repeated_source_records,
        "canonical_id_conflicts": canonical_id_conflicts,
        "quality_status": (
            "conflicts_detected"
            if score_conflicts or repeated_source_records or canonical_id_conflicts
            else "review_required"
            if duplicate_candidates
            else "no_conflicts_detected"
        ),
        "limitations": [
            "Exact labels and kickoff are used; aliases and kickoff corrections require an explicit reconciliation layer.",
            "Duplicate candidates are reported, never automatically merged or discarded.",
            "No source is authenticated and no conflicting score is selected automatically.",
            "A clean report does not prove dataset completeness or provider accuracy.",
        ],
    }
