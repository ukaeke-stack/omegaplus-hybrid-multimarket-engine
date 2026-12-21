"""Strict StatsBomb Open Data reader; never fabricates result-publication times."""
from __future__ import annotations
import json
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

@dataclass(frozen=True, slots=True)
class StatsBombMatch:
    match_id: str
    competition_id: int
    season_id: int
    competition_name: str
    season_name: str
    match_date: date
    kickoff_local: str | None
    kickoff_timezone: str | None
    kickoff_utc: datetime | None
    home_team: str
    away_team: str
    home_goals: int
    away_goals: int
    match_last_updated_utc: datetime | None
    competition_match_available_utc: datetime | None
    result_available_at_utc: None = None
    source_url: str = "https://github.com/hudl/open-data"

def _timestamp(value, field):
    if value in (None, ""):
        return None
    if not isinstance(value, str):
        raise ValueError(f"{field} must be an ISO-8601 string")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field} must be ISO-8601") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must include timezone")
    return parsed.astimezone(timezone.utc)

def load_statsbomb_open_data(competitions_path, matches_root, *, timezone_by_competition=None):
    """Load JSON exports. Convert kickoff only with an explicit IANA timezone map.

    Competition-season match_available and per-match last_updated are retained as
    metadata only. Neither is evidence of when an individual final score became public.
    """
    competitions = json.loads(Path(competitions_path).read_text(encoding="utf-8"))
    if not isinstance(competitions, list):
        raise ValueError("competitions.json must be a JSON array")
    metadata = {}
    for item in competitions:
        key = (item.get("competition_id"), item.get("season_id"))
        if not all(isinstance(v, int) and not isinstance(v, bool) for v in key):
            raise ValueError("competition_id and season_id must be integers")
        if key in metadata:
            raise ValueError(f"duplicate competition-season metadata: {key}")
        metadata[key] = item
    files = sorted(Path(matches_root).rglob("*.json"))
    if not files:
        raise ValueError("no match JSON files found")
    tzmap = timezone_by_competition or {}
    seen, rows = set(), []
    for path in files:
        payload = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(payload, list):
            raise ValueError(f"{path}: expected JSON array")
        for m in payload:
            mid = m.get("match_id")
            comp, season = m.get("competition") or {}, m.get("season") or {}
            cid, sid = comp.get("competition_id"), season.get("season_id")
            if not isinstance(mid, int) or isinstance(mid, bool) or mid < 1 or mid in seen:
                raise ValueError(f"invalid or duplicate match_id: {mid}")
            seen.add(mid)
            key = (cid, sid)
            if key not in metadata:
                raise ValueError(f"missing competition metadata: {key}")
            if m.get("match_status") != "available":
                raise ValueError(f"match {mid}: only available matches accepted")
            try:
                day = date.fromisoformat(m["match_date"])
            except (KeyError, TypeError, ValueError) as exc:
                raise ValueError(f"match {mid}: invalid match_date") from exc
            home, away = m.get("home_team") or {}, m.get("away_team") or {}
            hn, an = home.get("name") or home.get("home_team_name"), away.get("name") or away.get("away_team_name")
            if not hn or not an:
                raise ValueError(f"match {mid}: missing team names")
            hg, ag = m.get("home_score"), m.get("away_score")
            if any(isinstance(x, bool) or not isinstance(x, int) or x < 0 for x in (hg, ag)):
                raise ValueError(f"match {mid}: invalid final score")
            local_kickoff = m.get("kick_off")
            tzname = tzmap.get(cid)
            kickoff_utc = None
            if local_kickoff and tzname:
                try:
                    wall = datetime.combine(day, datetime.strptime(local_kickoff, "%H:%M:%S.%f").time())
                    kickoff_utc = wall.replace(tzinfo=ZoneInfo(tzname)).astimezone(timezone.utc)
                except (ValueError, ZoneInfoNotFoundError) as exc:
                    raise ValueError(f"match {mid}: invalid kickoff timezone mapping") from exc
            meta = metadata[key]
            rows.append(StatsBombMatch(
                match_id=str(mid), competition_id=cid, season_id=sid,
                competition_name=str(comp.get("competition_name") or ""),
                season_name=str(season.get("season_name") or ""),
                match_date=day, kickoff_local=local_kickoff,
                kickoff_timezone=tzname, kickoff_utc=kickoff_utc,
                home_team=hn, away_team=an, home_goals=hg, away_goals=ag,
                match_last_updated_utc=_timestamp(m.get("last_updated"), "last_updated"),
                competition_match_available_utc=_timestamp(meta.get("match_available"), "match_available"),
            ))
    if not rows:
        raise ValueError("no matches in StatsBomb export")
    return rows
