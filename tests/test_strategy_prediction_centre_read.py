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
    def __init__(self, page=None):
        self.calls = []
        self.page = page or {"items": [{"match_id": "m1"}], "next_cursor": None, "has_more": False}

    def list_forecasts_page_for_account(self, account_id, market_id, candidate_id, *, limit, cursor):
        self.calls.append((account_id, market_id, candidate_id, limit, cursor))
        return self.page


class ReportService:
    def __init__(self, report=None):
        self.calls = []
        self.report = report or {
            "account_id": "account-1",
            "market_id": "over_2_5",
            "candidate_id": "champion",
            "settlement_verification": "verified_audit_backed",
            "verification_audit_fingerprint": "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            "settled_count": 0,
            "settlement_evidence": [],
        }

    def build_for_account(self, account_id, market_id, candidate_id, **kwargs):
        self.calls.append((account_id, market_id, candidate_id, kwargs))
        return self.report


def make_service(allowed=True, report=None, page=None):
    ledger, reports, auth = Ledger(page), ReportService(report), Authorizer(allowed)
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
    assert ledger.calls == [("account-1", "over_2_5", "champion", 50, None)]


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
    service, _, reports, _ = make_service(report={
        "account_id": "account-1", "market_id": "over_2_5",
        "candidate_id": "champion", "settlement_verification": "unverified",
        "settled_count": 0, "settlement_evidence": [],
    })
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


@pytest.mark.parametrize("limit", [0, -1, 101, True, 1.5, "10"])
def test_invalid_page_limits_are_rejected_before_ledger_access(limit):
    service, ledger, _, _ = make_service()
    with pytest.raises(ValueError, match="limit"):
        service.list_forecasts(
            principal_id="user-1", account_id="account-1",
            market_id="over_2_5", candidate_id="champion", limit=limit,
        )
    assert ledger.calls == []


@pytest.mark.parametrize("cursor", ["", "   ", 123, "x" * 2049])
def test_invalid_cursors_are_rejected_before_ledger_access(cursor):
    service, ledger, _, _ = make_service()
    with pytest.raises(ValueError, match="cursor"):
        service.list_forecasts(
            principal_id="user-1", account_id="account-1",
            market_id="over_2_5", candidate_id="champion", cursor=cursor,
        )
    assert ledger.calls == []


def test_page_contract_rejects_inconsistent_continuation_state():
    service, _, _, _ = make_service(page={
        "items": [{"match_id": "m1"}], "next_cursor": None, "has_more": True
    })
    with pytest.raises(RuntimeError, match="inconsistent"):
        service.list_forecasts(
            principal_id="user-1", account_id="account-1",
            market_id="over_2_5", candidate_id="champion",
        )


def test_page_contract_rejects_non_object_items():
    service, _, _, _ = make_service(page={
        "items": ["not-a-record"], "next_cursor": None, "has_more": False
    })
    with pytest.raises(RuntimeError, match="items"):
        service.list_forecasts(
            principal_id="user-1", account_id="account-1",
            market_id="over_2_5", candidate_id="champion",
        )


def test_valid_cursor_and_limit_are_forwarded_after_authorization():
    service, ledger, _, auth = make_service()
    service.list_forecasts(
        principal_id="user-1", account_id="account-1",
        market_id="over_2_5", candidate_id="champion",
        limit=25, cursor="opaque-token",
    )
    assert auth.calls
    assert ledger.calls == [("account-1", "over_2_5", "champion", 25, "opaque-token")]


def test_read_service_rejects_unscoped_global_ledger_and_report_adapters():
    class GlobalLedger:
        def list_forecasts_page(self, market_id, candidate_id, *, limit, cursor):
            return {"items": [], "next_cursor": None, "has_more": False}

    class GlobalReports:
        def build(self, market_id, candidate_id, **kwargs):
            return {"settlement_verification": "verified_audit_backed"}

    with pytest.raises(ValueError, match="list_forecasts_page_for_account"):
        PredictionCentreReadService(
            ledger=GlobalLedger(), verified_report_service=ReportService(),
            authorizer=Authorizer(),
        )
    with pytest.raises(ValueError, match="build_for_account"):
        PredictionCentreReadService(
            ledger=Ledger(), verified_report_service=GlobalReports(),
            authorizer=Authorizer(),
        )

    
def test_performance_report_rejects_cross_account_identity_even_if_authorizer_allows():
    service, _, _, _ = make_service(report={
        "account_id": "another-account",
        "market_id": "over_2_5",
        "candidate_id": "champion",
        "settlement_verification": "verified_audit_backed",
        "settled_count": 0,
        "settlement_evidence": [],
    })
    with pytest.raises(PermissionError, match="identity"):
        service.get_performance_report(
            principal_id="user-1", account_id="account-1",
            market_id="over_2_5", candidate_id="champion",
        )


def test_performance_report_rejects_missing_or_unverified_evidence_rows():
    service, _, _, _ = make_service(report={
        "account_id": "account-1",
        "market_id": "over_2_5",
        "candidate_id": "champion",
        "settlement_verification": "verified_audit_backed",
        "verification_audit_fingerprint": "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        "settled_count": 1,
        "settlement_evidence": [{
            "settlement_id": "s1", "forecast_id": "f1",
            "verification": "unverified",
        }],
    })
    with pytest.raises(PermissionError, match="unverified settlement"):
        service.get_performance_report(
            principal_id="user-1", account_id="account-1",
            market_id="over_2_5", candidate_id="champion",
        )


def test_performance_report_requires_exact_verified_evidence_count():
    service, _, _, _ = make_service(report={
        "account_id": "account-1",
        "market_id": "over_2_5",
        "candidate_id": "champion",
        "settlement_verification": "verified_audit_backed",
        "verification_audit_fingerprint": "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        "settled_count": 2,
        "settlement_evidence": [{
            "settlement_id": "s1", "forecast_id": "f1",
            "verification": "verified_audit_match",
        }],
    })
    with pytest.raises(PermissionError, match="count"):
        service.get_performance_report(
            principal_id="user-1", account_id="account-1",
            market_id="over_2_5", candidate_id="champion",
        )
