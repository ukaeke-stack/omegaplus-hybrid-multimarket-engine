from decimal import Decimal

from omegaplus_engine.betting.controls import (
    PlatformBettingLimits, UserBettingSettings, WagerDecision, WagerRequest, authorize_wager,
)


def setup():
    platform = PlatformBettingLimits(
        maximum_stake=Decimal("100"), maximum_daily_exposure=Decimal("500"),
        maximum_daily_loss=Decimal("200"), approved_bookmakers=frozenset({"book-a"}),
        approved_jurisdictions=frozenset({"NG"}), live_execution_enabled=True,
    )
    user = UserBettingSettings(
        user_id="user-1", enabled=True, bookmaker="book-a", jurisdiction="NG",
        maximum_stake=Decimal("50"), daily_budget=Decimal("150"),
        daily_loss_limit=Decimal("75"), minimum_confidence=.7,
        allowed_markets=frozenset({"over_2_5"}),
    )
    request = WagerRequest(
        user_id="user-1", wager_id="w-1", bookmaker="book-a", jurisdiction="NG",
        market_id="over_2_5", competition="league-a", stake=Decimal("20"),
        confidence=.82, current_daily_exposure=Decimal("30"),
        current_daily_loss=Decimal("0"), account_connected_and_verified=True,
        market_approved=True, paper_trading_passed=True,
        integration_conformance_passed=True,
    )
    return platform, user, request


def test_all_controls_pass_only_for_opted_in_user_with_verified_preconditions():
    platform, user, request = setup()
    assert authorize_wager(request, user, platform).decision is WagerDecision.ALLOW


def test_opt_out_and_platform_disabled_fail_closed():
    platform, user, request = setup()
    from dataclasses import replace
    user = replace(user, enabled=False)
    result = authorize_wager(request, user, platform)
    assert result.decision is WagerDecision.DENY
    assert "user_opt_in_required" in result.reasons
    assert authorize_wager(request, user, replace(platform, live_execution_enabled=False)).decision is WagerDecision.DENY


def test_user_cannot_exceed_platform_or_personal_limits():
    platform, user, request = setup()
    from dataclasses import replace
    result = authorize_wager(replace(request, stake=Decimal("60")), user, platform)
    assert "per_wager_stake_limit_exceeded" in result.reasons
    result = authorize_wager(replace(request, current_daily_exposure=Decimal("140")), user, platform)
    assert "daily_exposure_limit_exceeded" in result.reasons


def test_duplicate_and_missing_pre_live_evidence_are_denied():
    platform, user, request = setup()
    from dataclasses import replace
    result = authorize_wager(replace(request, duplicate=True, paper_trading_passed=False), user, platform)
    assert "duplicate_wager" in result.reasons
    assert "pre_live_validation_incomplete" in result.reasons


def test_user_account_scope_mismatch_is_denied():
    platform, user, request = setup()
    from dataclasses import replace
    result = authorize_wager(replace(request, user_id="someone-else"), user, platform)
    assert result.decision is WagerDecision.DENY

def test_daily_loss_limit_includes_worst_case_new_stake():
    platform, user, request = setup()
    from dataclasses import replace
    result = authorize_wager(
        replace(request, current_daily_loss=Decimal("60"), stake=Decimal("20")),
        user, platform,
    )
    assert "daily_loss_limit_exceeded" in result.reasons

def test_user_and_platform_emergency_stops_deny_execution():
    platform, user, request = setup()
    from dataclasses import replace
    assert "user_emergency_stop_active" in authorize_wager(
        request, replace(user, emergency_stop_active=True), platform
    ).reasons
    assert "platform_emergency_stop_active" in authorize_wager(
        request, user, replace(platform, emergency_stop_active=True)
    ).reasons
