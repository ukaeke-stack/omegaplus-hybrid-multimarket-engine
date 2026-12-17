import pytest

from omegaplus_engine.strategy.account_trusted_settlement_verifier import (
    AccountTrustedSettlementVerificationUnavailable,
    DisabledAccountSettlementVerifier,
)


def test_disabled_verifier_rejects_even_well_formed_account_settlements():
    verifier = DisabledAccountSettlementVerifier()
    with pytest.raises(AccountTrustedSettlementVerificationUnavailable):
        verifier.verify_account_settlements(
            account_id="acct-a",
            market_id="over_2_5",
            candidate_id="champion",
            settlement_evidence=[{
                "settlement_id": "settle-1",
                "forecast_id": "forecast-1",
                "home_goals": 2,
                "away_goals": 1,
                "outcome": 1,
            }],
        )


def test_disabled_verifier_validates_request_shape_before_failing_closed():
    verifier = DisabledAccountSettlementVerifier()
    with pytest.raises(ValueError, match="account_id"):
        verifier.verify_account_settlements(
            account_id=" ",
            market_id="over_2_5",
            candidate_id="champion",
            settlement_evidence=[],
        )
    with pytest.raises(ValueError, match="list of objects"):
        verifier.verify_account_settlements(
            account_id="acct-a",
            market_id="over_2_5",
            candidate_id="champion",
            settlement_evidence=["not-an-object"],
        )


def test_disabled_verifier_reason_is_configurable_and_nonempty():
    verifier = DisabledAccountSettlementVerifier(reason="provider trust setup pending")
    with pytest.raises(
        AccountTrustedSettlementVerificationUnavailable,
        match="provider trust setup pending",
    ):
        verifier.verify_account_settlements(
            account_id="acct-a",
            market_id="over_2_5",
            candidate_id="champion",
            settlement_evidence=[],
        )
    with pytest.raises(ValueError, match="reason"):
        DisabledAccountSettlementVerifier(reason=" ")
