import pytest
from omegaplus_engine.data.tenant_storage import TenantStorageRouter
from omegaplus_engine.strategy.prediction_centre_read import PredictionCentreReadService

class Authorizer:
    def __init__(self,allowed=True): self.allowed,self.calls=allowed,[]
    def can_read(self,**kwargs): self.calls.append(kwargs); return self.allowed

def make_service(tmp_path,allowed=True):
    router=TenantStorageRouter(tmp_path/"tenant-db")
    auth=Authorizer(allowed)
    return PredictionCentreReadService(authorizer=auth,storage_router=router),router,auth

def test_forecast_reads_open_authorized_account_database(tmp_path):
    service,router,auth=make_service(tmp_path)
    result=service.list_forecasts(principal_id="user-1",account_id="account-1",market_id="over_2_5",candidate_id="champion")
    assert result["items"]==[]
    assert auth.calls[0]["resource"]=="forecast_history"
    assert list(router._accounts)==["account-1"]
    router.close()

def test_denied_account_never_opens_tenant_storage(tmp_path):
    service,router,_=make_service(tmp_path,False)
    with pytest.raises(PermissionError,match="not authorized"):
        service.list_forecasts(principal_id="user-1",account_id="other",market_id="over_2_5",candidate_id="champion")
    with pytest.raises(PermissionError,match="not authorized"):
        service.get_performance_report(principal_id="user-1",account_id="other",market_id="over_2_5",candidate_id="champion")
    assert router._accounts=={}
    router.close()

def test_blank_identity_is_rejected_before_authorizer(tmp_path):
    service,router,auth=make_service(tmp_path)
    with pytest.raises(ValueError,match="principal_id"):
        service.list_forecasts(principal_id=" ",account_id="account-1",market_id="over_2_5",candidate_id="champion")
    assert auth.calls==[] and router._accounts=={}
    router.close()
