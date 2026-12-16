import pytest

from omegaplus_engine.strategy.prediction_centre_read import PredictionCentreReadService


class Authorizer:
    def __init__(self, allowed=True):
        self.allowed = allowed
        self.calls = []

    def can_read(self, **kwargs):
        self.calls.append(kwargs)
        return self.allowed


class Ledger:
    def __init__(self):
        self.calls = []

    def list_forecasts_page(self, market_id, candidate_id, *, limit, cursor):
        self.calls.append((market_id, candidate_id, limit, cursor))
        return {"items": [{"match_id": "m1"}], "next_cursor": None, "has_more": False}


class ReportService:
    def __init__(self, report=None):
        self.calls = []
        self.report = report or {"settlement_verification": "verified_audit_backed"}

    def build(self, market_id, candidate_id, **kwargs):
        self.calls.append((market_id, candidate_id, kwargs))
        return self.report


def make_service(allowed=True, report=None):
    ledger, reports, auth = Ledger(), ReportService(report), Authorizer(allowed)
    return PredictionCentreReadService(
        ledger=ledger, verified_report_service=reports, authorizer=auth
    ), ledger, reports, auth


def test_forecast_reads_are_authorized_before_ledger_access():
    service, ledger, _, auth = make_service()
    result = service.list_forecasts(
        principal_id="user-1", account_id="account-1",
        market_id="over_2_5", candidate_id="champion",
    )
    assert result["items"] == [{"match_id": "m1"}]
    assert auth.calls[0]["resource"] == "forecast_history"
    assert ledger.calls == [("over_2_5", "champion", 50, None)]


def test_denied_account_never_reaches_ledger_or_report_builder():
    service, ledger, reports, _ = make_service(allowed=False)
    with pytest.raises(PermissionError, match="not authorized"):
        service.list_forecasts(
            principal_id="user-1", account_id="other-account",
            market_id="over_2_5", candidate_id="champion",
        )
    with pytest.raises(PermissionError, match="not authorized"):
        service.get_performance_report(
            principal_id="user-1", account_id="other-account",
            market_id="over_2_5", candidate_id="champion",
        )
    assert ledger.calls == []
    assert reports.calls == []


def test_performance_report_requires_verified_audit_backed_status():
    service, _, reports, _ = make_service(report={"settlement_verification": "unverified"})
    with pytest.raises(PermissionError, match="not backed"):
        service.get_performance_report(
            principal_id="user-1", account_id="account-1",
            market_id="over_2_5", candidate_id="champion",
        )
    assert len(reports.calls) == 1


def test_blank_identity_is_rejected_before_authorizer():
    service, _, _, auth = make_service()
    with pytest.raises(ValueError, match="principal_id"):
        service.list_forecasts(
            principal_id=" ", account_id="account-1",
            market_id="over_2_5", candidate_id="champion",
        )
    assert auth.calls == []
