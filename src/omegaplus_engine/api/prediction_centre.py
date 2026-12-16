"""Protected, framework-neutral HTTP adapter for Prediction Centre reads.

The adapter authenticates bearer tokens and resolves account membership from a
trusted server-side directory. Account IDs and query parameters are untrusted.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import re
from typing import Mapping, Protocol
from urllib.parse import unquote

from omegaplus_engine.auth.principal import (
    AccessTokenAuthenticator, AccountReadAuthorizer, AuthenticatedPrincipal,
)
from omegaplus_engine.strategy.prediction_centre_read import PredictionCentreReadService


class TrustedPrincipalDirectory(Protocol):
    """Server-side identity and account membership source."""
    def get(self, principal_id: str) -> AuthenticatedPrincipal | None: ...


@dataclass(frozen=True)
class APIResponse:
    status_code: int
    body: dict[str, object]


class _BoundDirectory:
    """Expose only the authenticated subject's current trusted directory record."""
    def __init__(self, directory: TrustedPrincipalDirectory,
                 authenticated: AuthenticatedPrincipal, now: float) -> None:
        self._directory = directory
        self._authenticated = authenticated
        self._now = now

    def get(self, principal_id: str) -> AuthenticatedPrincipal | None:
        if principal_id != self._authenticated.subject:
            return None
        current = self._directory.get(principal_id)
        if current is None:
            return None
        if (current.subject != self._authenticated.subject
                or current.issuer != self._authenticated.issuer
                or current.audience != self._authenticated.audience
                or current.expires_at <= self._now):
            return None
        return current


class PredictionCentreAPI:
    """Two protected GET routes; intentionally no write or settlement routes."""

    _FORECAST = re.compile(r"^/v1/accounts/([^/]+)/prediction-centre/forecasts$")
    _PERFORMANCE = re.compile(r"^/v1/accounts/([^/]+)/prediction-centre/performance$")

    def __init__(self, *, authenticator: AccessTokenAuthenticator,
                 principal_directory: TrustedPrincipalDirectory,
                 ledger: object, verified_report_service: object,
                 clock) -> None:
        self._authenticator = authenticator
        self._directory = principal_directory
        self._ledger = ledger
        self._reports = verified_report_service
        self._clock = clock

    @staticmethod
    def _bearer(headers: Mapping[str, str]) -> str:
        matches = [value for key, value in headers.items()
                   if isinstance(key, str) and key.lower() == "authorization"]
        if len(matches) != 1 or not isinstance(matches[0], str):
            raise PermissionError("missing or ambiguous authorization header")
        scheme, separator, token = matches[0].partition(" ")
        if not separator or scheme.lower() != "bearer" or not token.strip() or " " in token.strip():
            raise PermissionError("invalid bearer authorization header")
        return token.strip()

    @staticmethod
    def _strict_query(query: Mapping[str, str], allowed: set[str]) -> dict[str, str]:
        if not isinstance(query, Mapping):
            raise ValueError("query parameters must be a mapping")
        if any(not isinstance(k, str) or k not in allowed for k in query):
            raise ValueError("unsupported query parameter")
        if any(not isinstance(v, str) for v in query.values()):
            raise ValueError("query parameter values must be strings")
        return dict(query)

    @staticmethod
    def _integer(value: str | None, name: str, default: int,
                 minimum: int, maximum: int) -> int:
        if value is None:
            return default
        if not re.fullmatch(r"[0-9]+", value):
            raise ValueError(f"{name} must be an integer")
        result = int(value)
        if not minimum <= result <= maximum:
            raise ValueError(f"{name} must be between {minimum} and {maximum}")
        return result

    def handle(self, *, method: str, path: str, headers: Mapping[str, str],
               query: Mapping[str, str] | None = None) -> APIResponse:
        if not isinstance(method, str) or method.upper() != "GET":
            return APIResponse(405, {"error": "method_not_allowed"})
        if not isinstance(path, str):
            return APIResponse(404, {"error": "not_found"})
        forecast_match = self._FORECAST.fullmatch(path)
        performance_match = self._PERFORMANCE.fullmatch(path)
        match = forecast_match or performance_match
        if match is None:
            return APIResponse(404, {"error": "not_found"})
        account_id = unquote(match.group(1))
        if not account_id or "/" in account_id:
            return APIResponse(404, {"error": "not_found"})

        # Authentication failures are 401; account/resource authorization is 403.
        try:
            token = self._bearer(headers)
            authenticated = self._authenticator.authenticate(token)
            bound_directory = _BoundDirectory(self._directory, authenticated, self._clock())
            if bound_directory.get(authenticated.subject) is None:
                raise PermissionError("principal is not active")
        except (PermissionError, TypeError, AttributeError):
            return APIResponse(401, {"error": "unauthorized"})

        try:
            params = self._strict_query(
                query or {},
                {"market_id", "candidate_id", "limit", "cursor",
                 "window_start_utc", "window_end_utc", "minimum_samples", "page_size"},
            )
            market_id, candidate_id = params.get("market_id", ""), params.get("candidate_id", "")
            if not market_id.strip() or not candidate_id.strip():
                raise ValueError("market_id and candidate_id are required")
            service = PredictionCentreReadService(
                ledger=self._ledger,
                verified_report_service=self._reports,
                authorizer=AccountReadAuthorizer(directory=bound_directory, clock=self._clock),
            )

            if forecast_match:
                if any(key in params for key in ("window_start_utc", "window_end_utc", "minimum_samples", "page_size")):
                    raise ValueError("performance parameters are not valid for forecast history")
                limit = self._integer(params.get("limit"), "limit", 50, 1, 100)
                result = service.list_forecasts(
                    principal_id=authenticated.subject, account_id=account_id,
                    market_id=market_id, candidate_id=candidate_id,
                    limit=limit, cursor=params.get("cursor"),
                )
                return APIResponse(200, {"data": result})

            if "limit" in params or "cursor" in params:
                raise ValueError("pagination parameters are not valid for performance reports")
            start_raw, end_raw = params.get("window_start_utc"), params.get("window_end_utc")
            if not start_raw or not end_raw:
                raise ValueError("window_start_utc and window_end_utc are required")
            start = datetime.fromisoformat(start_raw.replace("Z", "+00:00"))
            end = datetime.fromisoformat(end_raw.replace("Z", "+00:00"))
            if start.tzinfo is None or end.tzinfo is None:
                raise ValueError("report window timestamps must include a timezone")
            minimum_samples = self._integer(params.get("minimum_samples"), "minimum_samples", 100, 1, 1_000_000)
            page_size = self._integer(params.get("page_size"), "page_size", 100, 1, 100)
            result = service.get_performance_report(
                principal_id=authenticated.subject, account_id=account_id,
                market_id=market_id, candidate_id=candidate_id,
                window_start_utc=start, window_end_utc=end,
                minimum_samples=minimum_samples, page_size=page_size,
            )
            return APIResponse(200, {"data": result})
        except PermissionError:
            return APIResponse(403, {"error": "forbidden"})
        except (ValueError, TypeError, KeyError):
            return APIResponse(400, {"error": "invalid_request"})
