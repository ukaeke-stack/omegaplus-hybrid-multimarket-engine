"""Leakage-safe rolling team features built only from earlier completed matches."""

from __future__ import annotations

from datetime import datetime
from typing import Iterable

from omegaplus_engine.data.ingest import MatchRecord


def build_team_form_features(
    history: Iterable[MatchRecord],
    *,
    home_team: str,
    away_team: str,
    kickoff_utc: datetime,
    window: int = 5,
) -> dict:
    """Calculate recent goals-for/against rates using prior fixtures only.

    Fixtures with kickoff equal to or later than the target kickoff are excluded.
    Team matching is exact after trimming and case-folding; alias resolution must
    happen in the reviewed team-mapping layer before calling this function.
    """
    if kickoff_utc.tzinfo is None or kickoff_utc.utcoffset() is None:
        raise ValueError("kickoff_utc must be timezone-aware")
    if isinstance(window, bool) or not isinstance(window, int) or window < 1:
        raise ValueError("window must be a positive integer")
    home_key, away_key = home_team.strip().casefold(), away_team.strip().casefold()
    if not home_key or not away_key or home_key == away_key:
        raise ValueError("home_team and away_team must be distinct non-empty names")

    prior = [row for row in history if row.kickoff_utc < kickoff_utc]
    prior.sort(key=lambda row: (row.kickoff_utc, row.match_id))

    def summarize(team_key: str, venue: str) -> dict:
        appearances = []
        for row in prior:
            is_home = row.home_team.strip().casefold() == team_key
            is_away = row.away_team.strip().casefold() == team_key
            if not (is_home or is_away):
                continue
            if venue == "home" and not is_home:
                continue
            if venue == "away" and not is_away:
                continue
            scored, conceded = (
                (row.home_goals, row.away_goals) if is_home
                else (row.away_goals, row.home_goals)
            )
            appearances.append((scored, conceded))
        selected = appearances[-window:]
        count = len(selected)
        return {
            "matches": count,
            "goals_for_per_match": (sum(x[0] for x in selected) / count) if count else None,
            "goals_against_per_match": (sum(x[1] for x in selected) / count) if count else None,
        }

    return {
        "feature_cutoff_utc": kickoff_utc.isoformat(),
        "window": window,
        "home_team": {
            "overall": summarize(home_key, "all"),
            "home_venue": summarize(home_key, "home"),
        },
        "away_team": {
            "overall": summarize(away_key, "all"),
            "away_venue": summarize(away_key, "away"),
        },
        "feature_policy": "strictly_before_target_kickoff",
    }
