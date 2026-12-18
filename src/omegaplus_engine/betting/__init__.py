"""User-scoped betting policy and execution safety contracts.

No bookmaker execution adapter is enabled by this package.
"""
from .controls import (
    PlatformBettingLimits,
    UserBettingSettings,
    WagerAuthorization,
    WagerDecision,
    WagerRequest,
    authorize_wager,
)

__all__ = [
    "PlatformBettingLimits",
    "UserBettingSettings",
    "WagerAuthorization",
    "WagerDecision",
    "WagerRequest",
    "authorize_wager",
]
