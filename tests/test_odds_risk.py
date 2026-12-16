from decimal import Decimal

import pytest

from omegaplus_engine.odds.risk import (
    PaperRiskPolicy, RiskPosition, evaluate_paper_exposure,
)


def position(position_id, *, match="match-a", group="goals-match-a", stake="5"):
    return RiskPosition(
        position_id=position_id, match_id=match, market_id="over_2_5",
        correlation_group=group, stake=Decimal(stake),
    )


def policy():
    return PaperRiskPolicy(bankroll=Decimal("1000"))


def evaluate(existing, proposed, **kwargs):
    values = {"current_bankroll": "1000", "peak_bankroll": "1000"}
    values.update(kwargs)
    return evaluate_paper_exposure(existing, proposed, policy(), **values)


def test_accepts_position_inside_all_paper_limits():
    result = evaluate([], position("p-1", stake="5"))
    assert result["accepted"] is True
    assert result["paper_only"] is True
    assert result["execution_authorized"] is False
    assert result["stake_recommendation"] is False
    assert result["check_fingerprint"].startswith("sha256:")


def test_rejects_single_stake_limit():
    result = evaluate([], position("p-1", stake="10.01"))
    assert "single_stake_limit_exceeded" in result["violations"]


def test_rejects_match_exposure_aggregation():
    existing = [position("p-1", stake="20")]
    result = evaluate(existing, position("p-2", stake="15"))
    assert "match_exposure_limit_exceeded" in result["violations"]


def test_rejects_correlated_exposure_across_markets_or_fixtures():
    existing = [position("p-1", match="match-a", group="shared-risk", stake="26")]
    result = evaluate(
        existing, position("p-2", match="match-b", group="shared-risk", stake="26")
    )
    assert "correlation_exposure_limit_exceeded" in result["violations"]


def test_rejects_total_exposure_across_unrelated_matches():
    existing = [
        position("p-1", match="match-1", group="g1", stake="50"),
        position("p-2", match="match-2", group="g2", stake="50"),
    ]
    result = evaluate(existing, position("p-3", match="match-3", group="g3", stake="5"))
    assert "total_exposure_limit_exceeded" in result["violations"]


def test_rejects_drawdown_beyond_policy():
    result = evaluate([], position("p-1"), current_bankroll="790", peak_bankroll="1000")
    assert "drawdown_limit_exceeded" in result["violations"]


def test_rejects_duplicate_position_identity():
    with pytest.raises(ValueError, match="already exists"):
        evaluate([position("p-1")], position("p-1"))


def test_rejects_invalid_bankroll_order():
    with pytest.raises(ValueError, match="cannot exceed"):
        evaluate([], position("p-1"), current_bankroll="1001", peak_bankroll="1000")


def test_rejects_non_finite_or_negative_stake():
    with pytest.raises(ValueError, match="finite positive"):
        position("p-1", stake="-1")
    with pytest.raises(ValueError, match="finite positive"):
        position("p-2", stake="NaN")


def test_policy_can_disable_exposure_by_zero_cap():
    zero_cap = PaperRiskPolicy(
        bankroll=Decimal("1000"), max_single_stake_fraction=Decimal("0")
    )
    result = evaluate_paper_exposure(
        [], position("p-1", stake="1"), zero_cap,
        current_bankroll="1000", peak_bankroll="1000",
    )
    assert result["accepted"] is False
    assert "single_stake_limit_exceeded" in result["violations"]


def test_drawdown_is_reported_even_when_within_limit():
    result = evaluate([], position("p-1"), current_bankroll="950", peak_bankroll="1000")
    assert result["accepted"] is True
    assert Decimal(result["drawdown_fraction"]) == Decimal("0.05")


def test_drawdown_exactly_at_limit_is_allowed():
    result = evaluate([], position("p-1"), current_bankroll="800", peak_bankroll="1000")
    assert result["accepted"] is True
    assert Decimal(result["drawdown_fraction"]) == Decimal("0.2")


def test_drawdown_above_limit_is_rejected_and_correlation_basis_disclosed():
    result = evaluate([], position("p-1"), current_bankroll="799", peak_bankroll="1000")
    assert result["accepted"] is False
    assert result["correlation_basis"] == "caller_assigned_group; not statistically inferred"
