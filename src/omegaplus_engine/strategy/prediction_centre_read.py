"""Authorization-gated, tenant-routed Prediction Centre reads."""
from __future__ import annotations
from typing import Any, Protocol

class ReadAuthorizer(Protocol):
    def can_read(self, *, principal_id: str, account_id: str, resource: str,
                 market_id: str, candidate_id: str) -> bool: ...

class TenantStorageProvider(Protocol):
    def open_account(self, account_id: str) -> Any: ...

def _required(value: str, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string")
    return value.strip()

class PredictionCentreReadService:
    """Authorize the account before opening its physically isolated database."""
    def __init__(self, *, authorizer: ReadAuthorizer, storage_router: TenantStorageProvider):
        if not callable(getattr(authorizer, "can_read", None)):
            raise ValueError("authorizer must expose can_read")
        if not callable(getattr(storage_router, "open_account", None)):
            raise ValueError("storage_router must expose open_account")
        self.authorizer, self.storage_router = authorizer, storage_router

    def _authorize(self, principal_id, account_id, market_id, candidate_id, resource):
        principal = _required(principal_id, "principal_id")
        account = _required(account_id, "account_id")
        market = _required(market_id, "market_id")
        candidate = _required(candidate_id, "candidate_id")
        if self.authorizer.can_read(principal_id=principal, account_id=account,
                resource=resource, market_id=market, candidate_id=candidate) is not True:
            raise PermissionError("account is not authorized to read this resource")
        return account, market, candidate

    def list_forecasts(self, *, principal_id, account_id, market_id, candidate_id,
                       limit=50, cursor=None) -> dict[str, Any]:
        account, market, candidate = self._authorize(
            principal_id, account_id, market_id, candidate_id, "forecast_history")
        storage = self.storage_router.open_account(account)
        page = storage.ledger.list_forecasts_page(market, candidate, limit=limit, cursor=cursor)
        return {"items": page["items"], "next_cursor": page["next_cursor"], "has_more": page["has_more"]}

    def get_performance_report(self, *, principal_id, account_id, market_id, candidate_id,
                               **report_options) -> dict[str, Any]:
        from omegaplus_engine.strategy.performance_report import ShadowPerformanceReportService
        from omegaplus_engine.strategy.verified_performance_report import VerifiedPerformanceReportService
        account, market, candidate = self._authorize(
            principal_id, account_id, market_id, candidate_id, "verified_performance")
        storage = self.storage_router.open_account(account)
        base = ShadowPerformanceReportService(storage.ledger)
        report = VerifiedPerformanceReportService(base, storage.audit_store).build(
            market, candidate, **report_options)
        if report.get("settlement_verification") != "verified_audit_backed":
            raise PermissionError("performance report is not backed by verified settlement audit")
        return report
