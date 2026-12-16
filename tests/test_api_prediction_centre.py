import pytest
from omegaplus_engine.api.prediction_centre import PredictionCentreAPI
from omegaplus_engine.auth.principal import AccessTokenAuthenticator, AccountMembership, AuthenticatedPrincipal
from omegaplus_engine.data.tenant_storage import TenantStorageRouter

class Verifier:
    def verify(self, token):
        if token != "valid-token": raise ValueError("bad signature")
        return {"iss":"https://identity.test","sub":"subject-1","aud":["omegaplus-api"],"exp":2000,"nbf":900,"account_memberships":[]}
class Directory:
    def __init__(self, principal): self.principal=principal
    def get(self, subject): return self.principal if self.principal and self.principal.subject==subject else None

def make_api(tmp_path, principal=None):
    directory=Directory(principal or AuthenticatedPrincipal(subject="subject-1",issuer="https://identity.test",audience="omegaplus-api",expires_at=1900,memberships=(AccountMembership("account-a",("viewer",)),)))
    router=TenantStorageRouter(tmp_path/"tenants")
    auth=AccessTokenAuthenticator(verifier=Verifier(),issuer="https://identity.test",audience="omegaplus-api",clock=lambda:1000)
    api=PredictionCentreAPI(authenticator=auth,principal_directory=directory,storage_router=router,clock=lambda:1000)
    return api,router

def test_forecast_route_authenticates_and_opens_only_account_database(tmp_path):
    api,router=make_api(tmp_path)
    response=api.handle(method="GET",path="/v1/accounts/account-a/prediction-centre/forecasts",headers={"Authorization":"Bearer valid-token"},query={"market_id":"over_2_5","candidate_id":"champion","limit":"20"})
    assert response.status_code==200
    assert response.body["data"]["items"]==[]
    assert list(router._accounts)==["account-a"]
    router.close()

def test_missing_or_invalid_bearer_token_returns_401_before_storage_access(tmp_path):
    api,router=make_api(tmp_path)
    args={"method":"GET","path":"/v1/accounts/account-a/prediction-centre/forecasts","query":{"market_id":"over_2_5","candidate_id":"champion"}}
    assert api.handle(headers={},**args).status_code==401
    assert api.handle(headers={"Authorization":"Bearer forged"},**args).status_code==401
    assert router._accounts=={}
    router.close()

def test_non_member_account_returns_403_before_storage_access(tmp_path):
    api,router=make_api(tmp_path)
    response=api.handle(method="GET",path="/v1/accounts/account-other/prediction-centre/forecasts",headers={"Authorization":"Bearer valid-token"},query={"market_id":"over_2_5","candidate_id":"champion"})
    assert response.status_code==403
    assert router._accounts=={}
    router.close()

def test_performance_route_returns_only_verified_audit_backed_report(tmp_path):
    api,router=make_api(tmp_path)
    response=api.handle(method="GET",path="/v1/accounts/account-a/prediction-centre/performance",headers={"Authorization":"Bearer valid-token"},query={"market_id":"over_2_5","candidate_id":"champion","window_start_utc":"2026-01-01T00:00:00Z","window_end_utc":"2026-02-01T00:00:00Z","minimum_samples":"25","page_size":"50"})
    assert response.status_code==200
    assert response.body["data"]["settlement_verification"]=="verified_audit_backed"
    assert response.body["data"]["status"]=="insufficient_sample"
    router.close()

@pytest.mark.parametrize("query",[
 {"market_id":"over_2_5","candidate_id":"champion","limit":"0"},
 {"market_id":"over_2_5","candidate_id":"champion","unknown":"x"},
 {"market_id":"over_2_5"},
])
def test_invalid_forecast_query_returns_400_without_opening_storage(tmp_path,query):
    api,router=make_api(tmp_path)
    response=api.handle(method="GET",path="/v1/accounts/account-a/prediction-centre/forecasts",headers={"Authorization":"Bearer valid-token"},query=query)
    assert response.status_code==400 and router._accounts=={}
    router.close()

def test_unsupported_method_and_route_are_rejected(tmp_path):
    api,router=make_api(tmp_path)
    assert api.handle(method="POST",path="/v1/accounts/account-a/prediction-centre/forecasts",headers={"Authorization":"Bearer valid-token"}).status_code==405
    assert api.handle(method="GET",path="/v1/accounts/account-a/prediction-centre/write",headers={"Authorization":"Bearer valid-token"}).status_code==404
    assert router._accounts=={}
    router.close()

def test_expired_directory_identity_is_rejected_before_storage_access(tmp_path):
    expired=AuthenticatedPrincipal(subject="subject-1",issuer="https://identity.test",audience="omegaplus-api",expires_at=999,memberships=(AccountMembership("account-a",("viewer",)),))
    api,router=make_api(tmp_path,expired)
    response=api.handle(method="GET",path="/v1/accounts/account-a/prediction-centre/forecasts",headers={"Authorization":"Bearer valid-token"},query={"market_id":"over_2_5","candidate_id":"champion"})
    assert response.status_code==401 and router._accounts=={}
    router.close()
