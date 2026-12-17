"""Fail-closed construction of account performance report verification."""
from __future__ import annotations

from typing import Any

from omegaplus_engine.data.results_verification import ResultSourceTrustPolicy
from omegaplus_engine.strategy.account_settlement_audit_verifier import (
    AccountSettlementAuditVerifier,
)
from omegaplus_engine.strategy.account_trusted_settlement_verifier import (
    DisabledAccountSettlementVerifier,
)
from omegaplus_engine.strategy.account_verified_performance_report import (
    AccountVerifiedPerformanceReportService,
)


def create_account_performance_report_service(
    report_service: object,
    *,
    ledger: object,
    policy: ResultSourceTrustPolicy | None = None,
    enable_trusted_account_settlement_verification: bool = False,
    provider_ingestion_independently_audited: bool = False,
) -> AccountVerifiedPerformanceReportService:
    """Construct report service with deny-by-default verifier selection.

    Enabling the persisted audit verifier requires two explicit attestations:
    the feature flag and confirmation that the provider-specific authenticated
    ingestion/normalization path has been independently audited. This factory
    does not perform that audit or authenticate provider payloads itself.
    """
    if not isinstance(enable_trusted_account_settlement_verification, bool):
        raise ValueError("verification enable flag must be boolean")
    if not isinstance(provider_ingestion_independently_audited, bool):
        raise ValueError("provider ingestion audit flag must be boolean")

    if not enable_trusted_account_settlement_verification:
        verifier = DisabledAccountSettlementVerifier(
            reason="account settlement verification is disabled by configuration"
        )
    else:
        if not provider_ingestion_independently_audited:
            raise PermissionError(
                "provider ingestion must be independently audited before enabling account verification"
            )
        if not isinstance(policy, ResultSourceTrustPolicy):
            raise ValueError("an active ResultSourceTrustPolicy is required when verification is enabled")
        verifier = AccountSettlementAuditVerifier(ledger=ledger, policy=policy)

    return AccountVerifiedPerformanceReportService(report_service, verifier)
