"""Framework-neutral, authorization-gated read service for Prediction Centre data.

HTTP adapters must authenticate the caller and pass the verified principal identity.
Never populate principal_id from an untrusted request parameter.
"""
from __future__ import annotations

from typing import Any, Protocol


class ReadAuthorizer(Protocol):
    def can_read(
        self, *, principal_id: str, account_id: str, resource: str,
        market_id: str, candidate_id: str,
    ) -> bool: ...


def _required(value: str, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string")
    return value.strip()


class PredictionCentreReadService:
    """Expose forecast history and verified performance after account authorization.

    This service is deliberately transport-neutral. Authentication, session/token
    validation, rate limiting and HTTP response mapping belong to the API adapter.
    """

    def __init__(self, *, ledger: object, verified_report_service: object,
                 authorizer: ReadAuthorizer) -> None:
        if not callable(getattr(ledger, "list_forecasts_page", None)):
            raise ValueError("ledger must expose list_forecasts_page")
        if not callable(getattr(verified_report_service, "build", None)):
            raise ValueError("verified_report_service must expose build")
        if not callable(getattr(authorizer, "can_read", None)):
            raise ValueError("authorizer must expose can_read")
        self.ledger = ledger
        self.verified_report_service = verified_report_service
        self.authorizer = authorizer

    def _authorize(self, principal_id: str, account_id: str, market_id: str,
                   candidate_id: str, resource: str) -> tuple[str, str, str, str]:
        principal = _required(principal_id, "principal_id")
        account = _required(account_id, "account_id")
        market = _required(market_id, "market_id")
        candidate = _required(candidate_id, "candidate_id")
        allowed = self.authorizer.can_read(
            principal_id=principal,
            account_id=account,
            resource=resource,
            market_id=market,
            candidate_id=candidate,
        )
        if allowed is not True:
            raise PermissionError("account is not authorized to read this Prediction Centre resource")
        return principal, account, market, candidate

    def list_forecasts(
        self, *, principal_id: str, account_id: str, market_id: str,
        candidate_id: str, limit: int = 50, cursor: str | None = None,
    ) -> dict[str, Any]:
        _, _, market, candidate = self._authorize(
            principal_id, account_id, market_id, candidate_id, "forecast_history"
        )
        page = self.ledger.list_forecasts_page(
            market, candidate, limit=limit, cursor=cursor
        )
        # Return only the page contract; no write or settlement operation is exposed.
        return {
            "items": page["items"],
            "next_cursor": page["next_cursor"],
            "has_more": page["has_more"],
        }

    def get_performance_report(
        self, *, principal_id: str, account_id: str, market_id: str,
        candidate_id: str, **report_options: Any,
    ) -> dict[str, Any]:
        _, _, market, candidate = self._authorize(
            principal_id, account_id, market_id, candidate_id, "verified_performance"
        )
        report = self.verified_report_service.build(
            market, candidate, **report_options
        )
        if report.get("settlement_verification") != "verified_audit_backed":
            raise PermissionError("performance report is not backed by verified settlement audit")
        return report
