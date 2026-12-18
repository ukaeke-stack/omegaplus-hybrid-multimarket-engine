"""Per-user opt-in betting policy and fail-closed wager authorization.

This is a decision/control layer only. It does not connect to bookmakers or move funds.
A live execution adapter must separately prove identity, idempotency, settlement,
jurisdiction, account ownership, and operational conformance.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from enum import Enum


def _money(value: Decimal | str | int | float) -> Decimal:
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError("money values must be valid decimals") from exc
    if not amount.is_finite() or amount < 0:
        raise ValueError("money values must be finite and non-negative")
    return amount.quantize(Decimal("0.01"))


class WagerDecision(str, Enum):
    ALLOW = "allow"
    DENY = "deny"


@dataclass(frozen=True, slots=True)
class PlatformBettingLimits:
    maximum_stake: Decimal
    maximum_daily_exposure: Decimal
    maximum_daily_loss: Decimal
    approved_bookmakers: frozenset[str]
    approved_jurisdictions: frozenset[str]
    live_execution_enabled: bool = False
    emergency_stop_active: bool = False

    def __post_init__(self) -> None:
        for field in ("maximum_stake", "maximum_daily_exposure", "maximum_daily_loss"):
            object.__setattr__(self, field, _money(getattr(self, field)))
        if not self.approved_bookmakers or not self.approved_jurisdictions:
            raise ValueError("approved bookmakers and jurisdictions must be explicit")


@dataclass(frozen=True, slots=True)
class UserBettingSettings:
    user_id: str
    enabled: bool = False
    emergency_stop_active: bool = False
    bookmaker: str | None = None
    jurisdiction: str | None = None
    maximum_stake: Decimal = Decimal("0")
    daily_budget: Decimal = Decimal("0")
    daily_loss_limit: Decimal = Decimal("0")
    minimum_confidence: float = 0.0
    allowed_markets: frozenset[str] = frozenset()
    allowed_competitions: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        if not self.user_id.strip():
            raise ValueError("user_id is required")
        for field in ("maximum_stake", "daily_budget", "daily_loss_limit"):
            object.__setattr__(self, field, _money(getattr(self, field)))
        if not 0 <= self.minimum_confidence <= 1:
            raise ValueError("minimum_confidence must be between 0 and 1")


@dataclass(frozen=True, slots=True)
class WagerRequest:
    user_id: str
    wager_id: str
    bookmaker: str
    jurisdiction: str
    market_id: str
    competition: str
    stake: Decimal
    confidence: float
    current_daily_exposure: Decimal
    current_daily_loss: Decimal
    duplicate: bool = False
    account_connected_and_verified: bool = False
    market_approved: bool = False
    paper_trading_passed: bool = False
    integration_conformance_passed: bool = False


@dataclass(frozen=True, slots=True)
class WagerAuthorization:
    decision: WagerDecision
    reasons: tuple[str, ...]


def authorize_wager(
    request: WagerRequest,
    settings: UserBettingSettings,
    platform: PlatformBettingLimits,
) -> WagerAuthorization:
    """Evaluate every independent user/platform control; any failure denies."""
    reasons: list[str] = []
    stake = _money(request.stake)
    exposure = _money(request.current_daily_exposure)
    loss = _money(request.current_daily_loss)

    if request.user_id != settings.user_id:
        reasons.append("account_scope_mismatch")
    if not request.wager_id.strip():
        reasons.append("wager_id_required")
    if not settings.enabled:
        reasons.append("user_opt_in_required")
    if settings.emergency_stop_active:
        reasons.append("user_emergency_stop_active")
    if platform.emergency_stop_active:
        reasons.append("platform_emergency_stop_active")
    if not platform.live_execution_enabled:
        reasons.append("platform_live_execution_disabled")
    if not request.account_connected_and_verified:
        reasons.append("bookmaker_account_not_verified")
    if request.bookmaker not in platform.approved_bookmakers or request.bookmaker != settings.bookmaker:
        reasons.append("bookmaker_not_authorized")
    if request.jurisdiction not in platform.approved_jurisdictions or request.jurisdiction != settings.jurisdiction:
        reasons.append("jurisdiction_not_authorized")
    if not request.market_approved or request.market_id not in settings.allowed_markets:
        reasons.append("market_not_authorized")
    if settings.allowed_competitions and request.competition not in settings.allowed_competitions:
        reasons.append("competition_not_authorized")
    if request.duplicate:
        reasons.append("duplicate_wager")
    if not request.paper_trading_passed or not request.integration_conformance_passed:
        reasons.append("pre_live_validation_incomplete")
    if not 0 <= request.confidence <= 1 or request.confidence < settings.minimum_confidence:
        reasons.append("confidence_below_user_threshold")
    if stake <= 0:
        reasons.append("stake_must_be_positive")
    if stake > min(settings.maximum_stake, platform.maximum_stake):
        reasons.append("per_wager_stake_limit_exceeded")
    if exposure + stake > min(settings.daily_budget, platform.maximum_daily_exposure):
        reasons.append("daily_exposure_limit_exceeded")
    # Treat the full stake as the maximum possible loss for a single wager.
    if loss + stake > min(settings.daily_loss_limit, platform.maximum_daily_loss):
        reasons.append("daily_loss_limit_exceeded")
    return WagerAuthorization(
        decision=WagerDecision.DENY if reasons else WagerDecision.ALLOW,
        reasons=tuple(reasons),
    )
