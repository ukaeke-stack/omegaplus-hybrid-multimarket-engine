"""Historical market-feature aggregation with temporal and rights gates."""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from statistics import mean

from omegaplus_engine.data.schema_v2 import CanonicalMatchV2


def _utc(value: datetime, name: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")
    return value.astimezone(timezone.utc)


def aggregate_over_2_5_inputs(
    records: Sequence[CanonicalMatchV2],
    *,
    target_match_id: str,
    competition_id: str,
    home_team_id: str,
    away_team_id: str,
    prediction_at: datetime,
    available_at_by_match_id: Mapping[str, datetime],
    availability_evidence_by_match_id: Mapping[str, str],
    commercially_approved_match_ids: set[str] | frozenset[str],
    team_window: int = 5,
    competition_window: int = 50,
) -> dict[str, object]:
    """Calculate five inputs from same-competition results available pre-cutoff.

    Rights approval is supplied explicitly by the caller from its governed
    source registry. Missing approval or availability evidence excludes a row.
    Retrieval timestamps are never substituted for availability timestamps.
    """
    cutoff = _utc(prediction_at, "prediction_at")
    for name, value in (("target_match_id", target_match_id),
                        ("competition_id", competition_id),
                        ("home_team_id", home_team_id), ("away_team_id", away_team_id)):
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{name} must be non-empty")
    if home_team_id.casefold() == away_team_id.casefold():
        raise ValueError("home_team_id and away_team_id must differ")
    if not isinstance(team_window, int) or isinstance(team_window, bool) or team_window < 1:
        raise ValueError("team_window must be an integer of at least 1")
    if not isinstance(competition_window, int) or isinstance(competition_window, bool) or competition_window < 1:
        raise ValueError("competition_window must be an integer of at least 1")
    if not isinstance(commercially_approved_match_ids, (set, frozenset)):
        raise ValueError("commercially_approved_match_ids must be an explicit set")
    ids = [row.match_id for row in records]
    if len(ids) != len(set(ids)):
        raise ValueError("historical records contain duplicate match_id values")

    eligible = []
    for row in records:
        if row.match_id == target_match_id or row.competition_id != competition_id:
            continue
        if row.match_id not in commercially_approved_match_ids:
            continue
        if row.date_precision != "timestamp" or row.kickoff_utc is None:
            continue
        kickoff = _utc(row.kickoff_utc, "kickoff_utc")
        available = available_at_by_match_id.get(row.match_id)
        evidence = availability_evidence_by_match_id.get(row.match_id)
        if available is None or not isinstance(evidence, str) or not evidence.strip():
            continue
        available_utc = _utc(available, f"available_at[{row.match_id}]")
        if kickoff >= cutoff or available_utc >= cutoff:
            continue
        if available_utc < kickoff:
            raise ValueError(f"availability evidence predates kickoff for {row.match_id}")
        eligible.append(row)
    eligible.sort(key=lambda row: (_utc(row.kickoff_utc, "kickoff_utc"), row.match_id))

    home_key, away_key = home_team_id.casefold(), away_team_id.casefold()
    home_rows = [row for row in eligible if row.home_team.casefold() == home_key or row.away_team.casefold() == home_key][-team_window:]
    away_rows = [row for row in eligible if row.home_team.casefold() == away_key or row.away_team.casefold() == away_key][-team_window:]
    competition_rows = eligible[-competition_window:]

    def average(rows, team_key, scored):
        values = []
        for row in rows:
            is_home = row.home_team.casefold() == team_key
            values.append(float(
                (row.home_goals if is_home else row.away_goals)
                if scored else (row.away_goals if is_home else row.home_goals)
            ))
        return round(mean(values), 4) if values else None

    comp_goals = [float(row.home_goals + row.away_goals) for row in competition_rows]
    specs = (
        ("home_goals_for_avg", "team", home_team_id, average(home_rows, home_key, True), home_rows),
        ("home_goals_against_avg", "team", home_team_id, average(home_rows, home_key, False), home_rows),
        ("away_goals_for_avg", "team", away_team_id, average(away_rows, away_key, True), away_rows),
        ("away_goals_against_avg", "team", away_team_id, average(away_rows, away_key, False), away_rows),
        ("competition_goals_per_match", "competition", competition_id,
         round(mean(comp_goals), 4) if comp_goals else None, competition_rows),
    )
    features = []
    for key, scope_type, scope_id, value, sample in specs:
        sample_ids = [row.match_id for row in sample]
        features.append({
            "observation_id": f"{target_match_id}:{key}",
            "target_match_id": target_match_id,
            "feature_key": key,
            "domain": "team_statistics",
            "scope_type": scope_type,
            "scope_id": scope_id,
            "value": value,
            "sample_size": len(sample),
            "sample_match_ids": sample_ids,
            "availability_evidence_refs": sorted(
                availability_evidence_by_match_id[mid] for mid in sample_ids
            ),
            "source_ids": sorted({row.upstream_source for row in sample}),
            "source_urls": sorted({row.upstream_source_url for row in sample}),
            "licence_references": sorted({row.upstream_licence for row in sample}),
            "commercial_use_status": "commercial_approved",
            "available_at_cutoff_utc": cutoff.isoformat().replace("+00:00", "Z"),
        })
    return {
        "feature_version": "historical-over-2-5-inputs-v1",
        "target_match_id": target_match_id,
        "competition_id": competition_id,
        "prediction_at_utc": cutoff.isoformat().replace("+00:00", "Z"),
        "valid": all(feature["value"] is not None for feature in features),
        "production_ready": False,
        "eligible_historical_match_count": len(eligible),
        "features": features,
    }
