import pytest

from omegaplus_engine.data.results_verification import ResultSourceTrustPolicy
from omegaplus_engine.strategy.account_performance_report_factory import (
    create_account_performance_report_service,
)
from omegaplus_engine.strategy.account_settlement_audit_verifier import (
    AccountSettlementAuditVerifier,
)
from omegaplus_engine.strategy.account_trusted_settlement_verifier import (
    DisabledAccountSettlementVerifier,
)


class ReportBuilder:
    def build(self, account_id, market_id, candidate_id, **kwargs):
        return {
            "account_id": account_id,
            "market_id": market_id,
            "candidate_id": candidate_id,
            "settled_count": 0,
            "settlement_evidence": [],
        }


class Ledger:
    def list_verified_settlements_for_account(self, account, market, candidate):
        return []

    def get_fixture_binding_for_account(self, account, forecast):
        return None


def trust_policy():
    return ResultSourceTrustPolicy(
        trusted_source_ids=frozenset({"source-a", "source-b"}),
        minimum_independent_sources=2,
        source_independence_groups={"source-a": "group-a", "source-b": "group-b"},
    )


def test_factory_defaults_to_disabled_verifier():
    service = create_account_performance_report_service(
        ReportBuilder(), ledger=Ledger(), policy=trust_policy()
    )
    assert isinstance(service.verifier, DisabledAccountSettlementVerifier)
    with pytest.raises(PermissionError, match="disabled by configuration"):
        service.build_for_account("acct-1", "over_2_5", "champion")


def test_enable_flag_alone_cannot_bypass_provider_ingestion_gate():
    with pytest.raises(PermissionError, match="independently audited"):
        create_account_performance_report_service(
            ReportBuilder(), ledger=Ledger(), policy=trust_policy(),
            enable_trusted_account_settlement_verification=True,
        )


def test_explicitly_audited_configuration_selects_account_scoped_verifier():
    service = create_account_performance_report_service(
        ReportBuilder(), ledger=Ledger(), policy=trust_policy(),
        enable_trusted_account_settlement_verification=True,
        provider_ingestion_independently_audited=True,
    )
    assert isinstance(service.verifier, AccountSettlementAuditVerifier)


def test_enabled_configuration_requires_policy():
    with pytest.raises(ValueError, match="ResultSourceTrustPolicy"):
        create_account_performance_report_service(
            ReportBuilder(), ledger=Ledger(),
            enable_trusted_account_settlement_verification=True,
            provider_ingestion_independently_audited=True,
        )
