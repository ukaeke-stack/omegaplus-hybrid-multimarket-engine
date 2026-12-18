"""User-scoped betting policy and execution safety contracts.

No bookmaker execution adapter is enabled by this package.
"""
from .settings_store import UserBettingSettingsStore\nfrom .controls import (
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
    "authorize_wager",\n    "UserBettingSettingsStore",
]
