import pytest

from omegaplus_engine.api.prediction_centre import PredictionCentreAPI
from omegaplus_engine.auth.principal import (
    AccessTokenAuthenticator, AccountMembership, AuthenticatedPrincipal,
)


class Verifier:
    def verify(self, token):
        if token != "valid-token":
            raise ValueError("bad signature")
        return {
            "iss": "https://identity.test", "sub": "subject-1",
            "aud": ["omegaplus-api"], "exp": 2000, "nbf": 900,
            "account_memberships": [],
        }


class Directory:
    def __init__(self, principal):
        self.principal = principal
    def get(self, subject):
        return self.principal if self.principal and self.principal.subject == subject else None


class Ledger:
    def __init__(self):
        self.calls = []
    def list_forecasts_page(self, market_id, candidate_id, *, limit, cursor):
        self.calls.append((market_id, candidate_id, limit, cursor))
        return {"items": [{"match_id": "fixture-1"}], "next_cursor": None, "has_more": False}


class Reports:
    def __init__(self):
        self.calls = []
    def build(self, market_id, candidate_id, **kwargs):
        self.calls.append((market_id, candidate_id, kwargs))
        return {"settlement_verification": "verified_audit_backed", "report_id": "r1"}


def make_api(principal=None):
    directory = Directory(principal or AuthenticatedPrincipal(
        subject="subject-1", issuer="https://identity.test", audience="omegaplus-api",
        expires_at=1900,
        memberships=(AccountMembership("account-a", ("viewer",)),),
    ))
    ledger, reports = Ledger(), Reports()
    auth = AccessTokenAuthenticator(
        verifier=Verifier(), issuer="https://identity.test",
        audience="omegaplus-api", clock=lambda: 1000,
    )
    api = PredictionCentreAPI(
        authenticator=auth, principal_directory=directory,
        ledger=ledger, verified_report_service=reports, clock=lambda: 1000,
    )
    return api, ledger, reports


def test_forecast_route_authenticates_and_returns_page():
    api, ledger, _ = make_api()
    response = api.handle(
        method="GET",
        path="/v1/accounts/account-a/prediction-centre/forecasts",
        headers={"Authorization": "Bearer valid-token"},
        query={"market_id": "over_2_5", "candidate_id": "champion", "limit": "20"},
    )
    assert response.status_code == 200
    assert response.body["data"]["items"] == [{"match_id": "fixture-1"}]
    assert ledger.calls == [("over_2_5", "champion", 20, None)]


def test_missing_or_invalid_bearer_token_returns_401_before_data_access():
    api, ledger, reports = make_api()
    response = api.handle(
        method="GET", path="/v1/accounts/account-a/prediction-centre/forecasts",
        headers={}, query={"market_id": "over_2_5", "candidate_id": "champion"},
    )
    assert response.status_code == 401
    forged = api.handle(
        method="GET", path="/v1/accounts/account-a/prediction-centre/forecasts",
        headers={"Authorization": "Bearer forged"},
        query={"market_id": "over_2_5", "candidate_id": "champion"},
    )
    assert forged.status_code == 401
    assert ledger.calls == [] and reports.calls == []


def test_non_member_account_returns_403_before_data_access():
    api, ledger, reports = make_api()
    response = api.handle(
        method="GET", path="/v1/accounts/account-other/prediction-centre/forecasts",
        headers={"Authorization": "Bearer valid-token"},
        query={"market_id": "over_2_5", "candidate_id": "champion"},
    )
    assert response.status_code == 403
    assert ledger.calls == [] and reports.calls == []


def test_performance_route_requires_timezone_aware_window_and_passes_report_args():
    api, _, reports = make_api()
    response = api.handle(
        method="GET", path="/v1/accounts/account-a/prediction-centre/performance",
        headers={"Authorization": "Bearer valid-token"},
        query={
            "market_id": "over_2_5", "candidate_id": "champion",
            "window_start_utc": "2026-01-01T00:00:00Z",
            "window_end_utc": "2026-02-01T00:00:00Z",
            "minimum_samples": "25", "page_size": "50",
        },
    )
    assert response.status_code == 200
    assert response.body["data"]["settlement_verification"] == "verified_audit_backed"
    assert reports.calls[0][2]["minimum_samples"] == 25


@pytest.mark.parametrize("query", [
    {"market_id": "over_2_5", "candidate_id": "champion", "limit": "0"},
    {"market_id": "over_2_5", "candidate_id": "champion", "unknown": "x"},
    {"market_id": "over_2_5"},
])
def test_invalid_forecast_query_returns_400(query):
    api, ledger, _ = make_api()
    response = api.handle(
        method="GET", path="/v1/accounts/account-a/prediction-centre/forecasts",
        headers={"Authorization": "Bearer valid-token"}, query=query,
    )
    assert response.status_code == 400
    assert ledger.calls == []


def test_unsupported_method_and_route_are_rejected():
    api, ledger, _ = make_api()
    assert api.handle(
        method="POST", path="/v1/accounts/account-a/prediction-centre/forecasts",
        headers={"Authorization": "Bearer valid-token"},
    ).status_code == 405
    assert api.handle(
        method="GET", path="/v1/accounts/account-a/prediction-centre/write",
        headers={"Authorization": "Bearer valid-token"},
    ).status_code == 404
    assert ledger.calls == []


def test_expired_or_wrong_directory_identity_is_rejected():
    expired = AuthenticatedPrincipal(
        subject="subject-1", issuer="https://identity.test", audience="omegaplus-api",
        expires_at=999, memberships=(AccountMembership("account-a", ("viewer",)),),
    )
    api, ledger, _ = make_api(expired)
    response = api.handle(
        method="GET", path="/v1/accounts/account-a/prediction-centre/forecasts",
        headers={"Authorization": "Bearer valid-token"},
        query={"market_id": "over_2_5", "candidate_id": "champion"},
    )
    assert response.status_code == 401
    assert ledger.calls == []
