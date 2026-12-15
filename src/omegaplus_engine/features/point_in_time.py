"""Leakage-safe pre-match features from timestamped, authorized match records."""
from __future__ import annotations
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from statistics import mean
from omegaplus_engine.data.schema_v2 import CanonicalMatchV2

def _utc(value: datetime, name: str) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")
    return value.astimezone(timezone.utc)

def _avg(values: list[float]) -> float | None:
    return round(mean(values), 4) if values else None

def _summary(rows: Sequence[tuple[CanonicalMatchV2, bool]]) -> dict[str, object]:
    gf, ga, points = [], [], []
    clean, over = 0, 0
    for match, home in rows:
        scored = match.home_goals if home else match.away_goals
        conceded = match.away_goals if home else match.home_goals
        gf.append(float(scored)); ga.append(float(conceded))
        points.append(3.0 if scored > conceded else 1.0 if scored == conceded else 0.0)
        clean += int(conceded == 0)
        over += int(match.home_goals + match.away_goals >= 3)
    n = len(rows)
    return {"matches": n, "goals_for_avg": _avg(gf), "goals_against_avg": _avg(ga),
            "points_per_match": _avg(points),
            "clean_sheet_rate": round(clean / n, 4) if n else None,
            "over_2_5_rate": round(over / n, 4) if n else None}

def build_point_in_time_features(
    records: Sequence[CanonicalMatchV2], *, target_match_id: str,
    competition_id: str, home_team: str, away_team: str, prediction_at: datetime,
    available_at_by_match_id: Mapping[str, datetime], window: int = 5,
) -> dict[str, object]:
    """Use only completed, timestamped results independently evidenced as available pre-cutoff.

    Missing availability evidence, date-only records, same-time kickoffs and
    target/future records are excluded. retrieved_at_utc is not availability.
    """
    cutoff = _utc(prediction_at, "prediction_at")
    if not target_match_id.strip() or not competition_id.strip():
        raise ValueError("target_match_id and competition_id must be non-empty")
    if not home_team.strip() or not away_team.strip() or home_team.casefold() == away_team.casefold():
        raise ValueError("home_team and away_team must be non-empty and different")
    if window < 1:
        raise ValueError("window must be at least 1")
    eligible = []
    for row in records:
        if row.match_id == target_match_id or row.date_precision != "timestamp" or row.kickoff_utc is None:
            continue
        if _utc(row.kickoff_utc, "kickoff_utc") >= cutoff:
            continue
        available = available_at_by_match_id.get(row.match_id)
        if available is None or _utc(available, "available_at") >= cutoff:
            continue
        eligible.append(row)
    eligible.sort(key=lambda row: (row.kickoff_utc, row.match_id))
    hk, ak = home_team.casefold(), away_team.casefold()

    def team_rows(key: str, venue: str | None = None):
        selected = []
        for row in eligible:
            is_home, is_away = row.home_team.casefold() == key, row.away_team.casefold() == key
            if not (is_home or is_away): continue
            if venue == "home" and not is_home: continue
            if venue == "away" and not is_away: continue
            selected.append((row, is_home))
        return selected[-window:]

    h2h = [(row, row.home_team.casefold() == hk) for row in eligible
           if {row.home_team.casefold(), row.away_team.casefold()} == {hk, ak}][-window:]
    comp = [row for row in eligible if row.competition_id == competition_id][-window * 10:]
    totals = [float(row.home_goals + row.away_goals) for row in comp]
    return {
        "feature_version": "point-in-time-v1", "target_match_id": target_match_id,
        "prediction_at_utc": cutoff.isoformat().replace("+00:00", "Z"), "window": window,
        "home_team": {"overall": _summary(team_rows(hk)), "at_home": _summary(team_rows(hk, "home"))},
        "away_team": {"overall": _summary(team_rows(ak)), "away": _summary(team_rows(ak, "away"))},
        "head_to_head": _summary(h2h),
        "competition": {"matches": len(comp), "goals_per_match": _avg(totals),
                        "over_2_5_rate": round(sum(x >= 3 for x in totals) / len(totals), 4) if totals else None},
        "eligibility": {"historical_matches_considered": len(eligible),
                        "date_only_excluded": sum(r.date_precision != "timestamp" for r in records if r.match_id != target_match_id),
                        "availability_timestamp_required": True, "future_or_unavailable_rows_excluded": True},
    }
