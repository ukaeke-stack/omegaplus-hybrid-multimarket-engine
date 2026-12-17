"""Framework-neutral, authorization-gated read service for Prediction Centre data.

HTTP adapters must authenticate the caller and pass the verified principal identity.
Never populate principal_id from an untrusted request parameter.
"""
from __future__ import annotations

from typing import Any, Protocol
import re


class ReadAuthorizer(Protocol):
    def can_read(
        self, *, principal_id: str, account_id: str, resource: str,
        market_id: str, candidate_id: str,
    ) -> bool: ...


def _required(value: str, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string")
    return value.strip()


def _validate_page_request(limit: int, cursor: str | None) -> tuple[int, str | None]:
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
        raise ValueError("limit must be an integer between 1 and 100")
    if cursor is not None:
        if not isinstance(cursor, str) or not cursor.strip():
            raise ValueError("cursor must be a non-empty opaque string")
        if len(cursor) > 2048:
            raise ValueError("cursor exceeds the maximum supported length")
        cursor = cursor.strip()
    return limit, cursor


def _validate_page(page: object) -> dict[str, Any]:
    if not isinstance(page, dict):
        raise RuntimeError("forecast ledger returned an invalid page")
    items = page.get("items")
    next_cursor = page.get("next_cursor")
    has_more = page.get("has_more")
    if not isinstance(items, list) or any(not isinstance(item, dict) for item in items):
        raise RuntimeError("forecast ledger returned invalid page items")
    if next_cursor is not None and (
        not isinstance(next_cursor, str) or not next_cursor.strip()
    ):
        raise RuntimeError("forecast ledger returned an invalid continuation cursor")
    if not isinstance(has_more, bool):
        raise RuntimeError("forecast ledger returned an invalid has_more flag")
    if has_more != (next_cursor is not None):
        raise RuntimeError("forecast ledger page continuation state is inconsistent")
    return {"items": items, "next_cursor": next_cursor, "has_more": has_more}


class PredictionCentreReadService:
    """Expose forecast history and verified performance after account authorization.

    This service is transport-neutral. Authentication, token validation, rate
    limiting, HTTP status mapping, and request parsing belong to the API adapter.
    Account authorization is checked before any ledger or report access.
    """

    def __init__(self, *, ledger: object, verified_report_service: object,
                 authorizer: ReadAuthorizer) -> None:
        if not callable(getattr(ledger, "list_forecasts_page_for_account", None)):
            raise ValueError("ledger must expose list_forecasts_page_for_account")
        if not callable(getattr(verified_report_service, "build_for_account", None)):
            raise ValueError("verified_report_service must expose build_for_account")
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
        _, account, market, candidate = self._authorize(
            principal_id, account_id, market_id, candidate_id, "forecast_history"
        )
        limit, cursor = _validate_page_request(limit, cursor)
        page = self.ledger.list_forecasts_page_for_account(
            account, market, candidate, limit=limit, cursor=cursor
        )
        return _validate_page(page)

    def get_performance_report(
        self, *, principal_id: str, account_id: str, market_id: str,
        candidate_id: str, **report_options: Any,
    ) -> dict[str, Any]:
        _, account, market, candidate = self._authorize(
            principal_id, account_id, market_id, candidate_id, "verified_performance"
        )
        report = self.verified_report_service.build_for_account(
            account, market, candidate, **report_options
        )
        if not isinstance(report, dict):
            raise RuntimeError("performance report service returned an invalid report")
        if (report.get("account_id"), report.get("market_id"), report.get("candidate_id")) != (
            account, market, candidate
        ):
            raise PermissionError("performance report identity does not match authorized request")
        if report.get("settlement_verification") != "verified_audit_backed":
            raise PermissionError("performance report is not backed by verified settlement audit")
        audit_fingerprint = report.get("verification_audit_fingerprint")
        if not isinstance(audit_fingerprint, str) or re.fullmatch(r"sha256:[0-9a-f]{64}", audit_fingerprint) is None:
            raise PermissionError("performance report is missing its verification audit fingerprint")
        evidence = report.get("settlement_evidence")
        if not isinstance(evidence, list) or any(
            not isinstance(row, dict) or row.get("verification") != "verified_audit_match"
            for row in evidence
        ):
            raise PermissionError("performance report contains unverified settlement evidence")
        if report.get("settled_count") != len(evidence):
            raise PermissionError("performance report settlement count does not match verified evidence")
        return report
