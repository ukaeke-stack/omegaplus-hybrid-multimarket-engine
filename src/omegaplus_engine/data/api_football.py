"""API-Football v3 adapter with bounded retries and canonical data mapping.

The adapter reads its credential from the environment and never includes the
credential in exceptions or logs. It fetches fixture metadata, completed scores,
and per-fixture team statistics through explicit endpoint methods.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import json
import os
import time
import uuid
from typing import Callable
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.match_store import CanonicalMatchStore

DEFAULT_BASE_URL = "https://v3.football.api-sports.io"
COMPLETED_STATUSES = frozenset({"FT", "AET", "PEN"})
_CAPTURE_EVIDENCE_SEAL = object()


class ApiFootballError(RuntimeError):
    """Safe-to-display provider integration error with optional HTTP status."""

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


@dataclass(frozen=True, slots=True)
class ApiFootballResponseEvidence:
    """Immutable record of the exact HTTP response bytes observed by this client.

    The digest identifies captured bytes; it does not authenticate the provider
    or establish that the response is factually correct.
    """

    request_url: str
    request_correlation_id: str
    status_code: int
    retrieved_at_utc: datetime
    raw_body: bytes
    sha256: str
    response_headers: tuple[tuple[str, str], ...]
    _capture_seal: object = field(default=None, repr=False, compare=False)

    def has_valid_capture_seal(self) -> bool:
        expected = (
            _CAPTURE_EVIDENCE_SEAL, self.request_url, self.request_correlation_id,
            self.status_code, self.retrieved_at_utc, self.raw_body, self.sha256,
            self.response_headers,
        )
        return self._capture_seal == expected

    def to_ingest_evidence(self):
        """Adapt captured bytes to the shared raw-ingestion evidence contract."""
        from omegaplus_engine.data.ingest_evidence import capture_raw_response

        return capture_raw_response(
            source_id="api-football",
            request_correlation_id=self.request_correlation_id,
            retrieved_at_utc=self.retrieved_at_utc,
            raw_body=self.raw_body,
            response_headers=dict(self.response_headers),
        )


class ApiFootballClient:
    def __init__(
        self,
        api_key: str | None = None,
        *,
        base_url: str = DEFAULT_BASE_URL,
        timeout: float = 20.0,
        max_retries: int = 2,
        opener: Callable = urlopen,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ) -> None:
        key = api_key if api_key is not None else os.getenv("APIFOOTBALL_KEY")
        if not isinstance(key, str) or not key.strip():
            raise ApiFootballError(
                "API-Football key is missing. Set APIFOOTBALL_KEY in the service environment."
            )
        if timeout <= 0 or max_retries < 0:
            raise ValueError("timeout must be positive and max_retries cannot be negative")
        self._api_key = key.strip()
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout
        self._max_retries = max_retries
        self._opener = opener
        self._sleep = sleep
        self._clock = clock
        self._last_quota: dict[str, str] = {}

    @property
    def last_quota(self) -> dict[str, str]:
        """Return the latest allowlisted provider quota headers, if supplied."""
        return dict(self._last_quota)

    def _get_json_with_evidence(self, path: str, params: dict[str, str | int]) -> tuple[dict, ApiFootballResponseEvidence]:
        url = f"{self._base_url}/{path.lstrip('/')}?{urlencode(params)}"
        request = Request(
            url,
            headers={
                "x-apisports-key": self._api_key,
                "Accept": "application/json",
                "User-Agent": "OMEGAPLUS-Hybrid-Engine/0.1",
            },
            method="GET",
        )
        request_correlation_id = str(uuid.uuid4())
        for attempt in range(self._max_retries + 1):
            try:
                with self._opener(request, timeout=self._timeout) as response:
                    status = getattr(response, "status", 200)
                    raw = response.read()
                    headers = getattr(response, "headers", None)
                    allowed_quota_headers = (
                        "x-ratelimit-requests-limit",
                        "x-ratelimit-requests-remaining",
                        "x-ratelimit-limit",
                        "x-ratelimit-remaining",
                    )
                    if headers is not None:
                        self._last_quota = {
                            name: str(headers.get(name))
                            for name in allowed_quota_headers
                            if headers.get(name) is not None
                        }
                if status == 204:
                    payload = {"errors": [], "response": [], "paging": {"current": 1, "total": 1}}
                    retrieved_at = self._clock()
                    allowed_headers = tuple(sorted(self._allowlisted_response_headers(headers).items()))
                    body = bytes(raw)
                    digest = hashlib.sha256(body).hexdigest()
                    evidence = ApiFootballResponseEvidence(
                        request_url=url, request_correlation_id=request_correlation_id, status_code=status, retrieved_at_utc=retrieved_at,
                        raw_body=body, sha256=digest, response_headers=allowed_headers,
                        _capture_seal=(_CAPTURE_EVIDENCE_SEAL, url, request_correlation_id, status, retrieved_at, body, digest, allowed_headers),
                    )
                    return payload, evidence
                if status != 200:
                    raise ApiFootballError(f"API-Football returned HTTP {status}.")
                try:
                    payload = json.loads(raw.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                    raise ApiFootballError("API-Football returned invalid JSON.") from exc
                if not isinstance(payload, dict):
                    raise ApiFootballError("API-Football returned an unexpected response shape.")
                errors = payload.get("errors")
                if errors:
                    # Do not echo provider payloads: they can contain sensitive metadata.
                    raise ApiFootballError("API-Football rejected the request; check key, plan and parameters.")
                if not isinstance(payload.get("response"), list):
                    raise ApiFootballError("API-Football response is missing its result list.")
                retrieved_at = datetime.now(timezone.utc)
                allowed_headers = tuple(sorted(self._allowlisted_response_headers(headers).items()))
                body = bytes(raw)
                digest = hashlib.sha256(body).hexdigest()
                evidence = ApiFootballResponseEvidence(
                    request_url=url, request_correlation_id=request_correlation_id,
                    status_code=status, retrieved_at_utc=retrieved_at,
                    raw_body=body, sha256=digest, response_headers=allowed_headers,
                    _capture_seal=(_CAPTURE_EVIDENCE_SEAL, url, request_correlation_id, status, retrieved_at, body, digest, allowed_headers),
                )
                return payload, evidence
            except HTTPError as exc:
                code = exc.code
                if code in (401, 403):
                    raise ApiFootballError(
                        f"API-Football authentication/permission failed (HTTP {code}); verify the key and subscription.",
                        status_code=code,
                    ) from None
                if code == 429 and attempt < self._max_retries:
                    retry_after = exc.headers.get("Retry-After") if exc.headers else None
                    try:
                        delay = min(max(float(retry_after), 1.0), 30.0) if retry_after else min(2 ** attempt, 8)
                    except ValueError:
                        delay = min(2 ** attempt, 8)
                    self._sleep(delay)
                    continue
                if 500 <= code <= 599 and attempt < self._max_retries:
                    self._sleep(min(2 ** attempt, 8))
                    continue
                raise ApiFootballError(
                    f"API-Football request failed with HTTP {code}.",
                    status_code=code,
                ) from None
            except (URLError, OSError):
                # urlopen may raise socket.timeout, ConnectionResetError, or other
                # OSError subclasses directly rather than wrapping them in URLError.
                if attempt < self._max_retries:
                    self._sleep(min(2 ** attempt, 8))
                    continue
                raise ApiFootballError("Could not reach API-Football after retrying.") from None
        raise ApiFootballError("API-Football request exhausted its retry budget.")

    @staticmethod
    def _allowlisted_response_headers(headers) -> dict[str, str]:
        allowed = (
            "x-ratelimit-requests-limit", "x-ratelimit-requests-remaining",
            "x-ratelimit-limit", "x-ratelimit-remaining", "content-type", "date",
        )
        if headers is None:
            return {}
        return {name: str(headers.get(name)) for name in allowed if headers.get(name) is not None}

    def _get_json(self, path: str, params: dict[str, str | int]) -> dict:
        """Backward-compatible JSON-only response method."""
        payload, _ = self._get_json_with_evidence(path, params)
        return payload

    def fetch_completed_fixtures_page_with_evidence(
        self, date: str, *, page: int = 1, timezone_name: str = "Africa/Lagos"
    ) -> tuple[list[dict], int, ApiFootballResponseEvidence]:
        """Fetch one validated results page and retain immutable response evidence."""
        try:
            parsed_date = datetime.strptime(date, "%Y-%m-%d").date()
        except (TypeError, ValueError) as exc:
            raise ValueError("date must use YYYY-MM-DD format") from exc
        if parsed_date.isoformat() != date:
            raise ValueError("date must use YYYY-MM-DD format")
        if isinstance(page, bool) or not isinstance(page, int) or page < 1:
            raise ValueError("page must be a positive integer")
        if not isinstance(timezone_name, str) or not timezone_name.strip():
            raise ValueError("timezone_name must be a non-empty IANA timezone name")

        payload, response_evidence = self._get_json_with_evidence(
            "fixtures", {"date": date, "timezone": timezone_name, "page": page}
        )
        fixtures = payload["response"]
        if any(not isinstance(item, dict) for item in fixtures):
            raise ApiFootballError("API-Football returned a malformed fixture entry.")
        paging = payload.get("paging", {})
        if not isinstance(paging, dict):
            raise ApiFootballError("API-Football returned invalid pagination metadata.")
        current_page = paging.get("current", page)
        total_pages = paging.get("total", page)
        if (
            isinstance(current_page, bool)
            or not isinstance(current_page, int)
            or current_page != page
            or isinstance(total_pages, bool)
            or not isinstance(total_pages, int)
            or total_pages < 1
            or total_pages < page
        ):
            raise ApiFootballError("API-Football returned inconsistent pagination metadata.")
        return fixtures, total_pages, response_evidence

    def fetch_completed_fixtures_page(
        self, date: str, *, page: int = 1, timezone_name: str = "Africa/Lagos"
    ) -> tuple[list[dict], int]:
        """Backward-compatible page API; callers needing provenance use the evidence variant."""
        fixtures, total_pages, _ = self.fetch_completed_fixtures_page_with_evidence(
            date, page=page, timezone_name=timezone_name
        )
        return fixtures, total_pages

    def fetch_completed_fixtures(
        self, date: str, *, timezone_name: str = "Africa/Lagos", max_pages: int = 100
    ) -> list[dict]:
        try:
            parsed_date = datetime.strptime(date, "%Y-%m-%d").date()
        except (TypeError, ValueError) as exc:
            raise ValueError("date must use YYYY-MM-DD format") from exc
        if parsed_date.isoformat() != date:
            raise ValueError("date must use YYYY-MM-DD format")
        if isinstance(max_pages, bool) or not isinstance(max_pages, int) or max_pages < 1:
            raise ValueError("max_pages must be a positive integer")

        fixtures: list[dict] = []
        page = 1
        total_pages = None
        while page <= max_pages:
            payload = self._get_json(
                "fixtures", {"date": date, "timezone": timezone_name, "page": page}
            )
            current = payload["response"]
            if any(not isinstance(item, dict) for item in current):
                raise ApiFootballError("API-Football returned a malformed fixture entry.")
            fixtures.extend(current)
            paging = payload.get("paging", {})
            if not isinstance(paging, dict):
                raise ApiFootballError("API-Football returned invalid pagination metadata.")
            raw_current_page = paging.get("current", page)
            raw_total_pages = paging.get("total", page)
            if (
                isinstance(raw_current_page, bool)
                or not isinstance(raw_current_page, int)
                or raw_current_page != page
                or isinstance(raw_total_pages, bool)
                or not isinstance(raw_total_pages, int)
                or raw_total_pages < 1
                or raw_total_pages < page
            ):
                raise ApiFootballError("API-Football returned inconsistent pagination metadata.")
            total_pages = raw_total_pages
            if page >= total_pages:
                return fixtures
            page += 1
        raise ApiFootballError(
            f"API-Football pagination exceeded the configured {max_pages}-page safety limit."
        )

    def fetch_fixtures(
        self, date: str, *, timezone_name: str = "Africa/Lagos", max_pages: int = 100
    ) -> list[dict]:
        """Return all fixture statuses for a date in the requested timezone."""
        return self.fetch_completed_fixtures(
            date, timezone_name=timezone_name, max_pages=max_pages
        )


    def fetch_fixture_statistics(
        self, fixture_id: int, *, include_halves: bool = False
    ) -> list[dict]:
        """Fetch provider-reported team statistics for one fixture.

        API-Football may return no content when statistics are unavailable.
        Competition coverage and account entitlement must be checked separately.
        """
        if isinstance(fixture_id, bool) or not isinstance(fixture_id, int) or fixture_id <= 0:
            raise ValueError("fixture_id must be a positive integer")
        if not isinstance(include_halves, bool):
            raise ValueError("include_halves must be a boolean")
        params: dict[str, str | int] = {"fixture": fixture_id}
        if include_halves:
            params["half"] = "true"
        payload = self._get_json("fixtures/statistics", params)
        rows = payload["response"]
        if any(not isinstance(row, dict) for row in rows):
            raise ApiFootballError("API-Football returned a malformed fixture-statistics entry.")
        return rows



def completed_fixture_to_match_record(
    fixture: dict, *, retrieved_at_utc: datetime | None = None
) -> MatchRecord | None:
    """Convert one completed API-Football fixture; ignore non-final or invalid scores."""
    if not isinstance(fixture, dict):
        raise ValueError("fixture must be an object")
    try:
        fixture_info = fixture["fixture"]
        league = fixture["league"]
        teams = fixture["teams"]
        goals = fixture["goals"]
        fixture_id = fixture_info["id"]
        status = fixture_info["status"]["short"]
        kickoff = datetime.fromisoformat(
            str(fixture_info["date"]).replace("Z", "+00:00")
        )
        competition = league["name"]
        home_team = teams["home"]["name"]
        away_team = teams["away"]["name"]
        home_goals = goals["home"]
        away_goals = goals["away"]
    except (KeyError, TypeError, ValueError) as exc:
        raise ApiFootballError("API-Football fixture is missing required fields.") from exc

    if not isinstance(status, str) or not status.strip():
        raise ApiFootballError("API-Football fixture has an invalid status value.")
    if status.strip() not in COMPLETED_STATUSES:
        return None
    if isinstance(fixture_id, bool) or not isinstance(fixture_id, int) or fixture_id <= 0:
        raise ApiFootballError("API-Football fixture has an invalid provider ID.")
    if not all(isinstance(value, str) and value.strip() for value in (competition, home_team, away_team)):
        raise ApiFootballError("API-Football fixture has missing competition or team names.")
    if any(isinstance(value, bool) or not isinstance(value, int) or value < 0 for value in (home_goals, away_goals)):
        # Null scores and malformed values are not treated as settled results.
        return None
    if kickoff.tzinfo is None or kickoff.utcoffset() is None:
        raise ApiFootballError("API-Football kickoff timestamp is missing timezone information.")
    kickoff = kickoff.astimezone(timezone.utc)
    retrieved = datetime.now(timezone.utc) if retrieved_at_utc is None else retrieved_at_utc
    if not isinstance(retrieved, datetime):
        raise ValueError("retrieved_at_utc must be a datetime")
    if retrieved.tzinfo is None or retrieved.utcoffset() is None:
        raise ValueError("retrieved_at_utc must be timezone-aware")
    retrieved = retrieved.astimezone(timezone.utc)
    if retrieved < kickoff:
        raise ValueError("retrieved_at_utc cannot precede fixture kickoff")
    return MatchRecord(
        match_id=f"api-football:{fixture_id}",
        kickoff_utc=kickoff,
        competition=competition.strip(),
        home_team=home_team.strip(),
        away_team=away_team.strip(),
        home_goals=home_goals,
        away_goals=away_goals,
        source="api-football",
        retrieved_at_utc=retrieved,
    )


def import_completed_fixtures(
    client: ApiFootballClient,
    store: CanonicalMatchStore,
    date: str,
    *,
    retrieved_at_utc: datetime | None = None,
    run_ledger=None,
    timezone_name: str = "Africa/Lagos",
) -> dict[str, object]:
    """Fetch completed results for an explicit timezone and optionally append an ingestion-run summary."""
    if not isinstance(timezone_name, str) or not timezone_name.strip():
        raise ValueError("timezone_name must be a non-empty IANA timezone name")
    started = datetime.now(timezone.utc)
    fixtures = client.fetch_completed_fixtures(date, timezone_name=timezone_name)
    imported = skipped = new_count = reused_count = 0
    for fixture in fixtures:
        record = completed_fixture_to_match_record(
            fixture, retrieved_at_utc=retrieved_at_utc
        )
        if record is None:
            skipped += 1
            continue
        persisted = store.record_observation(record)
        imported += 1
        if persisted.get("status") == "observation_recorded":
            new_count += 1
        elif persisted.get("status") == "existing_observation_reused":
            reused_count += 1
        else:
            raise ApiFootballError("Results store returned an unknown persistence status.")

    counts: dict[str, object] = {
        "provider_fixtures_received": len(fixtures),
        "completed_results_persisted_or_reused": imported,
        "non_final_or_unsettled_skipped": skipped,
    }
    if run_ledger is not None:
        from omegaplus_engine.data.results_quality import audit_result_observations

        quality = audit_result_observations(store.all_observations())
        completed = datetime.now(timezone.utc)
        allowed_quota_names = {
            "x-ratelimit-requests-limit", "x-ratelimit-requests-remaining",
            "x-ratelimit-limit", "x-ratelimit-remaining",
        }
        quota_value = getattr(client, "last_quota", {})
        quota = {
            str(key).lower(): str(value)
            for key, value in quota_value.items()
            if str(key).lower() in allowed_quota_names
        } if isinstance(quota_value, dict) else {}
        run = {
            "run_id": str(uuid.uuid4()),
            "requested_date": date,
            "timezone_name": timezone_name,
            "started_at_utc": started.isoformat().replace("+00:00", "Z"),
            "completed_at_utc": completed.isoformat().replace("+00:00", "Z"),
            "provider_fixtures_received": len(fixtures),
            "completed_results_new": new_count,
            "completed_results_reused": reused_count,
            "non_final_or_unsettled_skipped": skipped,
            "quality_findings": int(quality["finding_count"]),
            "quota": quota,
            "report": {
                "quality_scope": "all_persisted_observations",
                "quality_status": quality["status"],
                "quality_finding_codes": quality["finding_codes"],
                "observation_count": quality["observation_count"],
                "mutations_performed": quality["mutations_performed"],
            },
        }
        counts["ingestion_run"] = {**run, **run_ledger.record(run)}
        counts["quality_report"] = quality
        counts["completed_results_new"] = new_count
        counts["completed_results_reused"] = reused_count
    return counts


def fixture_to_record(
    fixture: dict, *, retrieved_at_utc: datetime | None = None
):
    """Convert fixture metadata without inventing a score or result."""
    from omegaplus_engine.data.fixture_store import FixtureRecord

    if not isinstance(fixture, dict):
        raise ValueError("fixture must be an object")
    try:
        info = fixture["fixture"]
        league = fixture["league"]
        teams = fixture["teams"]
        status_info = info["status"]
        fixture_id = info["id"]
        kickoff = datetime.fromisoformat(str(info["date"]).replace("Z", "+00:00"))
        competition = league["name"]
        home_team = teams["home"]["name"]
        away_team = teams["away"]["name"]
        status = status_info["short"]
    except (KeyError, TypeError, ValueError) as exc:
        raise ApiFootballError("API-Football fixture is missing required fields.") from exc

    if isinstance(fixture_id, bool) or not isinstance(fixture_id, int) or fixture_id <= 0:
        raise ApiFootballError("API-Football fixture has an invalid provider ID.")
    if kickoff.tzinfo is None or kickoff.utcoffset() is None:
        raise ApiFootballError("API-Football kickoff timestamp is missing timezone information.")
    if not all(isinstance(value, str) and value.strip() for value in (
        competition, home_team, away_team, status
    )):
        raise ApiFootballError("API-Football fixture has missing competition, team, or status data.")

    retrieved = datetime.now(timezone.utc) if retrieved_at_utc is None else retrieved_at_utc
    if not isinstance(retrieved, datetime):
        raise ValueError("retrieved_at_utc must be a datetime")
    if retrieved.tzinfo is None or retrieved.utcoffset() is None:
        raise ValueError("retrieved_at_utc must be timezone-aware")
    retrieved = retrieved.astimezone(timezone.utc)
    kickoff = kickoff.astimezone(timezone.utc)

    return FixtureRecord(
        fixture_id=f"api-football:{fixture_id}",
        kickoff_utc=kickoff,
        competition=competition.strip(),
        home_team=home_team.strip(),
        away_team=away_team.strip(),
        status=status.strip(),
        source="api-football",
        retrieved_at_utc=retrieved,
    )


def import_fixture_observations(
    client: ApiFootballClient,
    store,
    date: str,
    *,
    timezone_name: str = "Africa/Lagos",
    retrieved_at_utc: datetime | None = None,
) -> dict[str, int]:
    """Persist every fixture status for a Nigeria-local calendar date."""
    started = datetime.now(timezone.utc)
    fixtures = client.fetch_fixtures(date, timezone_name=timezone_name)
    new_count = reused_count = 0
    for fixture in fixtures:
        result = store.record_observation(
            fixture_to_record(fixture, retrieved_at_utc=retrieved_at_utc)
        )
        if result.get("status") == "observation_recorded":
            new_count += 1
        elif result.get("status") == "existing_observation_reused":
            reused_count += 1
        else:
            raise ApiFootballError("Fixture store returned an unknown persistence status.")

    quality = store.quality_report()
    completed = datetime.now(timezone.utc)
    allowed_quota_names = {
        "x-ratelimit-requests-limit", "x-ratelimit-requests-remaining",
        "x-ratelimit-limit", "x-ratelimit-remaining",
    }
    quota_value = getattr(client, "last_quota", {})
    quota = {
        str(key).lower(): str(value)
        for key, value in quota_value.items()
        if str(key).lower() in allowed_quota_names
    } if isinstance(quota_value, dict) else {}
    run = {
        "run_id": str(uuid.uuid4()),
        "requested_date": date,
        "timezone_name": timezone_name,
        "started_at_utc": started.isoformat().replace("+00:00", "Z"),
        "completed_at_utc": completed.isoformat().replace("+00:00", "Z"),
        "provider_fixtures_received": len(fixtures),
        "observations_new": new_count,
        "observations_reused": reused_count,
        "quality_findings": int(quality["finding_count"]),
        "quota": quota,
        "report": {
            "quality_status": quality["status"],
            "quality_finding_codes": sorted({
                item["code"] for item in quality["findings"]
            }),
        },
    }
    ledger_result = store.record_ingestion_run(run)
    return {
        "provider_fixtures_received": len(fixtures),
        "fixture_observations_persisted_or_reused": new_count + reused_count,
        "fixture_observations_new": new_count,
        "fixture_observations_reused": reused_count,
        "quality_findings": int(quality["finding_count"]),
        "ingestion_run": {**run, **ledger_result},
    }
