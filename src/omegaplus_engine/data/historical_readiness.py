"""Historical dataset readiness audit before training eligibility review.

This audit reports observed coverage and integrity. It does not import data,
resolve identities, approve licences, or authorize model training.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date
from typing import Iterable

from omegaplus_engine.data.schema_v2 import CanonicalMatchV2


def audit_historical_data_readiness(
    records: Iterable[CanonicalMatchV2],
    *,
    expected_competition_seasons: Iterable[tuple[str, str]] = (),
    approved_training_licences: Iterable[str] = (),
    minimum_rows_per_competition_season: int = 1,
) -> dict:
    """Summarize coverage, chronology, provenance and licence readiness.

    Expected competition-season pairs are supplied by the caller; absent pairs
    are reported as gaps, never interpreted as zero-match competitions unless
    they were explicitly included in that expected set.
    """
    rows = list(records)
    if not rows:
        raise ValueError("records must not be empty")
    if isinstance(minimum_rows_per_competition_season, bool) or not isinstance(
        minimum_rows_per_competition_season, int
    ) or minimum_rows_per_competition_season < 1:
        raise ValueError("minimum_rows_per_competition_season must be a positive integer")

    expected = set()
    for item in expected_competition_seasons:
        if (not isinstance(item, tuple) or len(item) != 2
                or not all(isinstance(value, str) and value.strip() for value in item)):
            raise ValueError("expected_competition_seasons must contain (competition_id, season) pairs")
        expected.add(item)

    approved = {value.strip().casefold() for value in approved_training_licences
                if isinstance(value, str) and value.strip()}
    counts = Counter((row.competition_id, row.season) for row in rows)
    coverage = [
        {"competition_id": competition_id, "season": season,
         "row_count": counts[(competition_id, season)],
         "meets_minimum": counts[(competition_id, season)] >= minimum_rows_per_competition_season}
        for competition_id, season in sorted(expected)
    ]
    coverage_gaps = [item for item in coverage if item["row_count"] == 0]
    below_minimum = [item for item in coverage if 0 < item["row_count"] < minimum_rows_per_competition_season]

    match_ids = Counter(row.match_id for row in rows)
    duplicate_match_ids = sorted(match_id for match_id, count in match_ids.items() if count > 1)

    fixture_groups = defaultdict(list)
    for row in rows:
        key = (
            row.competition_id, row.match_date.isoformat(),
            row.home_team.strip().casefold(), row.away_team.strip().casefold(),
        )
        fixture_groups[key].append(row)
    duplicate_fixture_groups = []
    conflicting_fixture_groups = []
    for key, group in sorted(fixture_groups.items()):
        if len(group) < 2:
            continue
        entry = {
            "competition_id": key[0], "match_date": key[1],
            "home_team": group[0].home_team, "away_team": group[0].away_team,
            "row_count": len(group),
            "match_ids": sorted(row.match_id for row in group),
        }
        duplicate_fixture_groups.append(entry)
        scores = {(row.home_goals, row.away_goals) for row in group}
        if len(scores) > 1:
            entry["score_variants"] = [list(score) for score in sorted(scores)]
            conflicting_fixture_groups.append(entry)

    licence_counts = Counter(row.upstream_licence.strip() for row in rows)
    licence_review_rows = sum(
        1 for row in rows if row.upstream_licence.strip().casefold() not in approved
    )
    timestamped = sum(1 for row in rows if row.date_precision == "timestamp")
    date_only = len(rows) - timestamped
    dates = [row.match_date for row in rows]
    source_counts = Counter(row.source for row in rows)
    upstream_counts = Counter(row.upstream_source for row in rows)

    blockers = []
    if duplicate_match_ids:
        blockers.append("duplicate_match_ids")
    if duplicate_fixture_groups:
        blockers.append("duplicate_fixture_groups_require_reconciliation")
    if coverage_gaps:
        blockers.append("expected_competition_seasons_missing")
    if below_minimum:
        blockers.append("competition_seasons_below_minimum_rows")
    if licence_review_rows:
        blockers.append("row_level_training_licence_review_required")
    if date_only:
        blockers.append("date_only_rows_cannot_enter_kickoff_ordered_features")

    return {
        "schema_version": "omegaplus-historical-data-readiness-v1",
        "row_count": len(rows),
        "date_coverage": {
            "first_match_date": min(dates).isoformat(),
            "last_match_date": max(dates).isoformat(),
        },
        "competition_count": len({row.competition_id for row in rows}),
        "season_count": len({row.season for row in rows}),
        "competition_season_count": len(counts),
        "competition_season_coverage": coverage,
        "expected_competition_season_count": len(expected),
        "coverage_gap_count": len(coverage_gaps),
        "below_minimum_count": len(below_minimum),
        "timestamp_precision_rows": timestamped,
        "date_only_rows": date_only,
        "date_only_share": round(date_only / len(rows), 8),
        "source_counts": dict(sorted(source_counts.items())),
        "upstream_source_counts": dict(sorted(upstream_counts.items())),
        "upstream_licence_counts": dict(sorted(licence_counts.items())),
        "approved_training_licences": sorted(approved),
        "licence_review_required_rows": licence_review_rows,
        "duplicate_match_ids": duplicate_match_ids,
        "duplicate_fixture_groups": duplicate_fixture_groups,
        "conflicting_fixture_groups": conflicting_fixture_groups,
        "blockers": blockers,
        "training_readiness": not blockers,
        "model_training_authorized": False,
        "model_evaluation_authorized": False,
        "forecasting_authorized": False,
        "production_authorized": False,
        "interpretation": "coverage_and_integrity_screen_only_requires_separate_human_source_and_licence_approval",
    }
