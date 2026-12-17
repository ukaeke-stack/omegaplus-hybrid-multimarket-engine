"""Fail-closed default for account-owned trusted settlement verification.

The existing authenticated-result pipeline verifies provider payloads and
reconciles independent sources for shared shadow settlements. It does not
prove that a result belongs to a particular account-owned publication. Until
an account-scoped fixture binding and audit writer are implemented, this
default verifier prevents the performance API from presenting those shared
events as account-owned proof.
"""
from __future__ import annotations

from typing import Any


class AccountTrustedSettlementVerificationUnavailable(PermissionError):
    """Raised when no production-grade account settlement verifier is configured."""


class DisabledAccountSettlementVerifier:
    """Explicit deny-by-default implementation of AccountSettlementVerifier.

    Inject this verifier in every environment until a concrete adapter can
    prove the account -> forecast -> canonical fixture binding and write an
    immutable account-owned audit event from authenticated provider evidence.
    It intentionally never inspects or reuses shared shadow settlement events.
    """

    def __init__(self, *, reason: str = "account-scoped trusted result verification is not configured") -> None:
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError("reason must be a non-empty string")
        self.reason = reason.strip()

    def verify_account_settlements(
        self, *, account_id: str, market_id: str, candidate_id: str,
        settlement_evidence: list[dict[str, Any]],
    ) -> dict[str, Any]:
        for name, value in (
            ("account_id", account_id),
            ("market_id", market_id),
            ("candidate_id", candidate_id),
        ):
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be a non-empty string")
        if not isinstance(settlement_evidence, list) or any(
            not isinstance(row, dict) for row in settlement_evidence
        ):
            raise ValueError("settlement_evidence must be a list of objects")
        raise AccountTrustedSettlementVerificationUnavailable(self.reason)
