"""API-Football v3 adapter with bounded retries and canonical data mapping.

The adapter reads its credential from the environment and never includes the
credential in exceptions or logs. It fetches fixture metadata, completed scores,
and per-fixture team statistics through explicit endpoint methods.
"""
from __future__ import annotations

from datetime import datetime, timezone
from http.client import HTTPException
from threading import local
from hashlib import sha256
from io import BytesIO
import json
import os
import time
import uuid
from typing import Callable
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit, urlunsplit
from urllib.request import Request, urlopen

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.match_store import CanonicalMatchStore
from omegaplus_engine.data.provider_transport_attempt_ledger import (
    ProviderTransportAttempt,
    ProviderTransportAttemptLedger,
)

DEFAULT_BASE_URL = "https://v3.football.api-sports.io"
COMPLETED_STATUSES = frozenset({"FT", "AET", "PEN"})


class ApiFootballError(RuntimeError):
    """Safe-to-display provider integration error with optional HTTP status."""

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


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
        transport_attempt_ledger: ProviderTransportAttemptLedger | None = None,
        transport_clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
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
        if not callable(transport_clock):
            raise TypeError("transport_clock must be callable")
        self._timeout = timeout
        self._max_retries = max_retries
        self._opener = opener
        self._sleep = sleep
        if transport_attempt_ledger is not None and not isinstance(
            transport_attempt_ledger, ProviderTransportAttemptLedger
        ):
            raise TypeError("transport_attempt_ledger must be a ProviderTransportAttemptLedger")
        self._transport_attempt_ledger = transport_attempt_ledger
        self._transport_clock = transport_clock
        self._transport_local = local()
        if transport_attempt_ledger is not None:
            try:
                base_parts = urlsplit(self._base_url)
                base_hostname = base_parts.hostname
                _ = base_parts.port
            except ValueError as exc:
                raise ValueError("base_url must be a valid HTTPS URL when transport capture is enabled") from exc
            if (
                base_parts.scheme != "https" or not base_hostname
                or base_parts.username is not None or base_parts.password is not None
                or base_parts.query or base_parts.fragment
                or any(character.isspace() for character in self._base_url)
            ):
                raise ValueError("base_url must be a safe HTTPS URL when transport capture is enabled")
        self._last_quota: dict[str, str] = {}

    @property
    def last_quota(self) -> dict[str, str]:
        """Return the latest allowlisted provider quota headers, if supplied."""
        return dict(self._last_quota)

    @property
    def transport_attempt_ledger(self) -> ProviderTransportAttemptLedger | None:
        """Return the configured request-level evidence store, if enabled."""
        return self._transport_attempt_ledger

    @property
    def last_transport_request_id(self) -> str | None:
        """Return this thread's most recent request ID for evidence correlation."""
        return getattr(self._transport_local, "request_id", None)

    def _get_json(self, path: str, params: dict[str, str | int]) -> dict:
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
        request_id = str(uuid.uuid4())
        self._transport_local.request_id = request_id
        parsed_url = urlsplit(url)
        safe_endpoint = urlunsplit((
            parsed_url.scheme, parsed_url.netloc, parsed_url.path, "", ""
        ))
        query_fingerprint = sha256(parsed_url.query.encode("utf-8")).hexdigest()

        def record_attempt(
            retry_index: int, started: datetime, *,
            status: int | None = None, raw: bytes | None = None,
            received: datetime | None = None, error_code: str | None = None,
        ) -> None:
            if self._transport_attempt_ledger is None:
                return
            recorded = self._transport_clock()
            self._transport_attempt_ledger.append(ProviderTransportAttempt(
                request_id=request_id,
                retry_index=retry_index,
                provider_id="api-football",
                request_started_at_utc=started,
                response_received_at_utc=received,
                ledger_recorded_at_utc=recorded,
                source_endpoint=safe_endpoint,
                http_status=status,
                raw_payload=raw,
                error_code=error_code,
                provenance={
                    "request_method": "GET",
                    "request_query_sha256": query_fingerprint,
                    "request_query_keys": ",".join(sorted(params)),
                    "transport_capture": "api_football_client_boundary",
                },
            ))

        for attempt in range(self._max_retries + 1):
            started = self._transport_clock() if self._transport_attempt_ledger else None
            try:
                with self._opener(request, timeout=self._timeout) as response:
                    status = getattr(response, "status", 200)
                    try:
                        raw = response.read()
                    except (URLError, OSError, HTTPException) as read_exc:
                        if self._transport_attempt_ledger:
                            received = self._transport_clock()
                            record_attempt(
                                attempt, started, status=status, raw=None,
                                received=received,
                                error_code=f"response_read_{type(read_exc).__name__}",
                            )
                        if attempt < self._max_retries:
                            self._sleep(min(2 ** attempt, 8))
                            continue
                        raise ApiFootballError(
                            "Could not read API-Football response after retrying.",
                            status_code=status,
                        ) from None
                    received = self._transport_clock() if self._transport_attempt_ledger else None
                    if self._transport_attempt_ledger:
                        record_attempt(
                            attempt, started, status=status, raw=raw,
                            received=received,
                            error_code=f"http_{status}" if status >= 400 else None,
                        )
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
                    return {"errors": [], "response": [], "paging": {"current": 1, "total": 1}}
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
                return payload
            except HTTPError as exc:
                code = exc.code
                if self._transport_attempt_ledger:
                    try:
                        body = exc.read()
                    except (URLError, OSError, HTTPException) as read_exc:
                        received = self._transport_clock()
                        record_attempt(
                            attempt, started, status=code, raw=None,
                            received=received,
                            error_code=f"response_read_{type(read_exc).__name__}",
                        )
                    else:
                        received = self._transport_clock()
                        record_attempt(
                            attempt, started, status=code, raw=body,
                            received=received, error_code=f"http_{code}",
                        )
                        # Preserve the body for any downstream HTTPError handling.
                        exc.fp = BytesIO(body)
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
            except (URLError, OSError) as exc:
                # urlopen may raise socket.timeout, ConnectionResetError, or other
                # OSError subclasses directly rather than wrapping them in URLError.
                if self._transport_attempt_ledger:
                    record_attempt(
                        attempt, started, error_code=type(exc).__name__
                    )
                if attempt < self._max_retries:
                    self._sleep(min(2 ** attempt, 8))
                    continue
                raise ApiFootballError("Could not reach API-Football after retrying.") from None
        raise ApiFootballError("API-Football request exhausted its retry budget.")

    def fetch_completed_fixtures_page(
        self, date: str, *, page: int = 1, timezone_name: str = "Africa/Lagos"
    ) -> tuple[list[dict], int]:
        """Fetch exactly one validated results page for durable backfill cursors."""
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

        payload = self._get_json(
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
