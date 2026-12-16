"""Default-deny readiness contract for a future live-execution capability.

This module does not place orders or provide a live execution adapter. Even when
all external governance inputs are asserted, the capability remains blocked
until a separately reviewed implementation changes LIVE_EXECUTION_IMPLEMENTED.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass


# Deliberately immutable in this release. A caller cannot enable live execution
# by constructing a permissive policy object.
LIVE_EXECUTION_IMPLEMENTED = False


@dataclass(frozen=True, slots=True)
class LiveExecutionAuthorization:
    """Evidence inputs for evaluating a future live capability; all deny by default."""

    deployment_switch_enabled: bool = False
    operator_authorized: bool = False
    legal_integration_approved: bool = False
    security_review_passed: bool = False
    independent_safety_tests_passed: bool = False
    account_controls_verified: bool = False
    adapter_registered: bool = False
    authorization_reference: str | None = None

    def __post_init__(self) -> None:
        boolean_fields = (
            "deployment_switch_enabled",
            "operator_authorized",
            "legal_integration_approved",
            "security_review_passed",
            "independent_safety_tests_passed",
            "account_controls_verified",
            "adapter_registered",
        )
        for field in boolean_fields:
            if type(getattr(self, field)) is not bool:
                raise ValueError(f"{field} must be a boolean")
        reference = self.authorization_reference
        if reference is not None and (
            not isinstance(reference, str) or not reference.strip()
        ):
            raise ValueError("authorization_reference must be a non-empty string when supplied")
        if self.operator_authorized and not reference:
            raise ValueError("operator authorization requires an auditable authorization_reference")


def evaluate_live_execution_gate(
    authorization: LiveExecutionAuthorization | None = None,
) -> dict:
    """Return default-deny readiness diagnostics; never executes or places orders."""
    if authorization is None:
        authorization = LiveExecutionAuthorization()
    if not isinstance(authorization, LiveExecutionAuthorization):
        raise ValueError("authorization must use LiveExecutionAuthorization")

    requirements = {
        "deployment_switch_disabled": authorization.deployment_switch_enabled,
        "operator_authorization_missing": authorization.operator_authorized,
        "legal_integration_not_approved": authorization.legal_integration_approved,
        "security_review_incomplete": authorization.security_review_passed,
        "independent_safety_tests_incomplete": authorization.independent_safety_tests_passed,
        "account_controls_unverified": authorization.account_controls_verified,
        "adapter_not_registered": authorization.adapter_registered,
    }
    blockers = [name for name, satisfied in requirements.items() if not satisfied]
    if not LIVE_EXECUTION_IMPLEMENTED:
        blockers.append("live_execution_implementation_not_available")

    payload = {
        "mode": "readiness_diagnostic_only",
        "default_deny": True,
        "live_execution_implemented": LIVE_EXECUTION_IMPLEMENTED,
        "live_execution_permitted": False,
        "authorization_inputs": asdict(authorization),
        "blockers": blockers,
        "execution_performed": False,
        "bookmaker_contacted": False,
        "funds_accessed": False,
    }
    payload["audit_fingerprint"] = "sha256:" + hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    return payload
