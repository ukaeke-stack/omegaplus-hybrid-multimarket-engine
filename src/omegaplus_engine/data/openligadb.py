"""Read-only OpenLigaDB season adapter with a durable response cache.

OpenLigaDB is community maintained. This adapter stores the API response and
retrieval time, but never treats the provider's last-update timestamp as public
result-availability evidence.
"""
from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from datetime import datetime, timezone
from pathlib import Path
import re
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from omegaplus_engine.data.ingest import MatchRecord


BASE_URL = "https://api.openligadb.de"
SOURCE_ID = "openligadb"
USER_AGENT = (
    "OMEGAPLUS-Hybrid-Engine/0.1 "
    "(https://github.com/ukaeke-stack/omegaplus-hybrid-multimarket-engine)"
)


def _http_get(url: str, timeout: float, user_agent: str) -> bytes:
    request = Request(
        url,
        headers={"Accept": "application/json", "User-Agent": user_agent},
    )
    with urlopen(request, timeout=timeout) as response:
        return response.read()


def _parse_utc(value: object, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"OpenLigaDB field {field} must be a non-empty ISO timestamp")
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"OpenLigaDB field {field} is not valid ISO-8601") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"OpenLigaDB field {field} must include a timezone")
    return parsed.astimezone(timezone.utc)


def _required_text(value: object, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"OpenLigaDB field {field} must be a non-empty string")
    return value.strip()


def _required_nonnegative_int(value: object, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"OpenLigaDB field {field} must be a non-negative integer")
    return value


class OpenLigaDBSeasonAdapter:
    """Fetch or reuse one complete league-season response.

    A cache file is mandatory. Once created, it is reused rather than silently
    overwritten, preserving the exact payload and retrieval timestamp used for
    an import. Delete or archive it explicitly to request a fresh provider pull.
    """

    source_id = SOURCE_ID

    def __init__(
        self,
        league_shortcut: str,
        season: int,
        cache_path: str | Path,
        *,
        timeout: float = 20.0,
        transport: Callable[[str, float, str], bytes] | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        if (
            not isinstance(league_shortcut, str)
            or not re.fullmatch(r"[A-Za-z0-9_-]{2,20}", league_shortcut)
        ):
            raise ValueError("league_shortcut must contain 2-20 letters, digits, '_' or '-'")
        if isinstance(season, bool) or not isinstance(season, int) or not 1900 <= season <= 2200:
            raise ValueError("season must be an integer between 1900 and 2200")
        if timeout <= 0:
            raise ValueError("timeout must be positive")
        self.league_shortcut = league_shortcut
        self.season = season
        self.path = Path(cache_path)
        self.timeout = timeout
        self._transport = transport or _http_get
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    @property
    def request_url(self) -> str:
        return f"{BASE_URL}/getmatchdata/{self.league_shortcut}/{self.season}"

    def _load_or_fetch_payload(self) -> tuple[list[object], datetime]:
        if self.path.exists():
            try:
                envelope = json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                raise ValueError(f"cached OpenLigaDB response is unreadable: {self.path}") from exc
            if (
                not isinstance(envelope, dict)
                or envelope.get("provider") != SOURCE_ID
                or envelope.get("request_url") != self.request_url
            ):
                raise ValueError(
                    "cached OpenLigaDB response does not match provider and league-season"
                )
            retrieved = _parse_utc(envelope.get("retrieved_at_utc"), "retrieved_at_utc")
            payload = envelope.get("payload")
        else:
            try:
                raw = self._transport(self.request_url, self.timeout, USER_AGENT)
            except (HTTPError, URLError, TimeoutError) as exc:
                raise RuntimeError(f"OpenLigaDB request failed: {exc}") from exc
            retrieved = self._clock()
            if retrieved.tzinfo is None or retrieved.utcoffset() is None:
                raise ValueError("adapter clock must return a timezone-aware datetime")
            retrieved = retrieved.astimezone(timezone.utc)
            try:
                payload = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise ValueError("OpenLigaDB returned invalid UTF-8 JSON") from exc
            if not isinstance(payload, list):
                raise ValueError("OpenLigaDB season response must be a JSON array")
            envelope = {
                "provider": SOURCE_ID,
                "request_url": self.request_url,
                "retrieved_at_utc": retrieved.isoformat().replace("+00:00", "Z"),
                "payload": payload,
            }
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(
                json.dumps(envelope, ensure_ascii=False, indent=2) + chr(10),
                encoding="utf-8",
            )
        if not isinstance(payload, list) or not payload:
            raise ValueError("OpenLigaDB season response contains no matches")
        return payload, retrieved

    def fetch_matches(self) -> list[MatchRecord]:
        payload, retrieved = self._load_or_fetch_payload()
        records: list[MatchRecord] = []
        seen_ids: set[str] = set()
        for index, item in enumerate(payload):
            if not isinstance(item, Mapping):
                raise ValueError(f"OpenLigaDB match row {index} must be an object")
            match_id = _required_nonnegative_int(item.get("matchID"), "matchID")
            if match_id <= 0:
                raise ValueError("OpenLigaDB field matchID must be a positive integer")
            stable_id = f"openligadb:{match_id}"
            if stable_id in seen_ids:
                raise ValueError(f"OpenLigaDB returned duplicate matchID {match_id}")
            seen_ids.add(stable_id)
            if item.get("leagueShortcut") not in (None, self.league_shortcut):
                raise ValueError(f"OpenLigaDB match {match_id} belongs to another league")
            if item.get("leagueSeason") not in (None, self.season):
                raise ValueError(f"OpenLigaDB match {match_id} belongs to another season")
            if item.get("matchIsFinished") is not True:
                continue
            kickoff = _parse_utc(item.get("matchDateTimeUTC"), "matchDateTimeUTC")
            if kickoff > retrieved:
                raise ValueError(
                    f"OpenLigaDB finished match {match_id} has kickoff after retrieval time"
                )
            team1 = item.get("team1")
            team2 = item.get("team2")
            if not isinstance(team1, Mapping) or not isinstance(team2, Mapping):
                raise ValueError(f"OpenLigaDB match {match_id} is missing team objects")
            home = _required_text(team1.get("teamName"), "team1.teamName")
            away = _required_text(team2.get("teamName"), "team2.teamName")
            competition = _required_text(item.get("leagueName"), "leagueName")
            results = item.get("matchResults")
            if not isinstance(results, list):
                raise ValueError(f"OpenLigaDB finished match {match_id} has no matchResults list")
            full_time = [
                result for result in results
                if isinstance(result, Mapping)
                and result.get("resultTypeKind") == "After90Minutes"
            ]
            if not full_time:
                raise ValueError(
                    f"OpenLigaDB finished match {match_id} has no explicit After90Minutes result"
                )
            highest_order = max(
                _required_nonnegative_int(result.get("resultOrderID"), "resultOrderID")
                for result in full_time
            )
            latest = [
                result for result in full_time
                if result.get("resultOrderID") == highest_order
            ]
            if len(latest) != 1:
                raise ValueError(f"OpenLigaDB match {match_id} has ambiguous full-time results")
            result = latest[0]
            records.append(MatchRecord(
                match_id=stable_id,
                kickoff_utc=kickoff,
                competition=competition,
                home_team=home,
                away_team=away,
                home_goals=_required_nonnegative_int(result.get("pointsTeam1"), "pointsTeam1"),
                away_goals=_required_nonnegative_int(result.get("pointsTeam2"), "pointsTeam2"),
                source=SOURCE_ID,
                retrieved_at_utc=retrieved,
            ))
        if not records:
            raise ValueError(
                "OpenLigaDB season has no finished matches with explicit 90-minute scores"
            )
        return records
