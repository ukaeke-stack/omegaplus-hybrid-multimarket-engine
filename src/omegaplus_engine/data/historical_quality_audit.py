"""Deterministic quality audit for already-authorized canonical match records.

This module audits local records only. It performs no acquisition and never
infers legal eligibility or ML training suitability from structural quality.
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
import unicodedata

from omegaplus_engine.data.schema_v2 import CanonicalMatchV2


def _team_key(value: str) -> str:
    """Conservative comparison key; never rewrites or merges source identities."""
    normalized = unicodedata.normalize("NFKC", value)
    return " ".join(normalized.split()).casefold()


def audit_historical_dataset(
    records: Iterable[CanonicalMatchV2],
    *,
    expected_seasons_by_competition: Mapping[str, Iterable[str]] | None = None,
    feature_rows_by_match_id: Mapping[str, Mapping[str, object]] | None = None,
) -> dict[str, object]:
    """Audit coverage, duplicate/conflicting fixtures and optional feature gaps.

    Expected seasons are assessed only when explicitly supplied. Feature
    availability counts treat None/blank as missing and numeric zero as present.
    Team normalization is diagnostic only and does not perform alias resolution.
    """
    rows = list(records)
    expected = expected_seasons_by_competition or {}
    features = feature_rows_by_match_id or {}

    duplicate_match_ids: dict[str, int] = defaultdict(int)
    fixture_groups: dict[tuple[str, str, str, str, str], list[CanonicalMatchV2]] = defaultdict(list)
    seasons_seen: dict[str, set[str]] = defaultdict(set)
    team_spellings: dict[str, set[str]] = defaultdict(set)
    feature_names: set[str] = set()

    for record in rows:
        duplicate_match_ids[record.match_id] += 1
        fixture_key = (
            record.competition_id,
            record.season,
            record.match_date.isoformat(),
            _team_key(record.home_team),
            _team_key(record.away_team),
        )
        fixture_groups[fixture_key].append(record)
        seasons_seen[record.competition_id].add(record.season)
        team_spellings[_team_key(record.home_team)].add(record.home_team)
        team_spellings[_team_key(record.away_team)].add(record.away_team)
        feature_names.update(features.get(record.match_id, {}).keys())

    duplicate_ids = {
        key: count for key, count in sorted(duplicate_match_ids.items()) if count > 1
    }
    duplicate_fixtures = []
    conflicting_fixtures = []
    independently_corroborated_fixtures = []
    source_disagreements = []
    single_source_fixtures = []
    for key, group in sorted(fixture_groups.items()):
        if len(group) < 2:
            continue
        fixture = {
            "competition_id": key[0],
            "season": key[1],
            "match_date": key[2],
            "home_team_normalized": key[3],
            "away_team_normalized": key[4],
            "record_count": len(group),
            "match_ids": sorted(record.match_id for record in group),
        }
        duplicate_fixtures.append(fixture)
        scores = {(record.home_goals, record.away_goals) for record in group}
        if len(scores) > 1:
            conflicting_fixtures.append({
                **fixture,
                "scorelines": [list(score) for score in sorted(scores)],
            })

        # Count distinct upstream identities, not rows, as independent evidence.
        scores_by_source: dict[str, set[tuple[int, int]]] = defaultdict(set)
        for record in group:
            scores_by_source[record.upstream_source].add(
                (record.home_goals, record.away_goals)
            )
        distinct_sources = sorted(scores_by_source)
        source_scorelines = {
            source: sorted(scorelines)
            for source, scorelines in sorted(scores_by_source.items())
        }
        if len(distinct_sources) < 2:
            single_source_fixtures.append(fixture)
        elif all(len(values) == 1 for values in scores_by_source.values()):
            independently_observed_scores = {
                next(iter(values)) for values in scores_by_source.values()
            }
            if len(independently_observed_scores) == 1:
                independently_corroborated_fixtures.append({
                    **fixture,
                    "source_ids": distinct_sources,
                    "agreed_scoreline": list(next(iter(independently_observed_scores))),
                })
            else:
                source_disagreements.append({
                    **fixture,
                    "source_scorelines": {
                        source: [list(score) for score in values]
                        for source, values in source_scorelines.items()
                    },
                })
        else:
            source_disagreements.append({
                **fixture,
                "source_scorelines": {
                    source: [list(score) for score in values]
                    for source, values in source_scorelines.items()
                },
                "reason": "at_least_one_source_has_conflicting_records",
            })

    missing_expected_seasons = []
    for competition_id, seasons in sorted(expected.items()):
        observed = seasons_seen.get(competition_id, set())
        for season in sorted(set(seasons) - observed):
            missing_expected_seasons.append({
                "competition_id": competition_id,
                "season": season,
            })

    variants = [
        {"normalized_key": key, "observed_spellings": sorted(values)}
        for key, values in sorted(team_spellings.items()) if len(values) > 1
    ]

    feature_availability = {}
    for field in sorted(feature_names):
        present = 0
        missing = 0
        zero = 0
        for record in rows:
            row = features.get(record.match_id, {})
            value = row.get(field)
            if value is None or (isinstance(value, str) and not value.strip()):
                missing += 1
            else:
                present += 1
                if isinstance(value, (int, float)) and not isinstance(value, bool) and value == 0:
                    zero += 1
        feature_availability[field] = {
            "present": present,
            "missing": missing,
            "numeric_zero": zero,
        }

    timestamped = sum(record.date_precision == "timestamp" for record in rows)
    date_only = len(rows) - timestamped
    return {
        "audit_status": "completed",
        "validation_scope": "local_canonical_records_only",
        "record_count": len(rows),
        "competition_count": len(seasons_seen),
        "season_coverage": {
            competition_id: sorted(seasons)
            for competition_id, seasons in sorted(seasons_seen.items())
        },
        "missing_expected_seasons": missing_expected_seasons,
        "date_precision": {
            "timestamped_records": timestamped,
            "date_only_records": date_only,
        },
        "duplicate_match_ids": duplicate_ids,
        "duplicate_fixtures": duplicate_fixtures,
        "conflicting_fixture_results": conflicting_fixtures,
        "source_reconciliation": {
            "independently_corroborated_fixture_count": len(independently_corroborated_fixtures),
            "source_disagreement_count": len(source_disagreements),
            "single_source_duplicate_fixture_count": len(single_source_fixtures),
            "independently_corroborated_fixtures": independently_corroborated_fixtures,
            "source_disagreements": source_disagreements,
            "single_source_duplicate_fixtures": single_source_fixtures,
            "interpretation": (
                "Agreement is descriptive evidence across distinct upstream_source labels; "
                "it does not prove source independence, accuracy, or rights."
            ),
        },
        "team_spelling_variants": variants,
        "feature_availability": feature_availability,
        "quality_gate": {
            "structural_review_required": bool(
                duplicate_ids or duplicate_fixtures or missing_expected_seasons
                or conflicting_fixtures or variants
            ),
            "training_eligible": False,
            "reason": (
                "Structural audit does not establish source rights, point-in-time "
                "validity, representativeness, or model-training approval."
            ),
        },
    }
