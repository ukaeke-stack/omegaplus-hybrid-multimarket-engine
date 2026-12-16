import pytest

from omegaplus_engine.odds.live_execution_gate import (
    LIVE_EXECUTION_IMPLEMENTED,
    LiveExecutionAuthorization,
    evaluate_live_execution_gate,
)


def test_gate_defaults_to_deny_without_authorization_inputs():
    result = evaluate_live_execution_gate()
    assert result["default_deny"] is True
    assert result["live_execution_permitted"] is False
    assert result["execution_performed"] is False
    assert result["bookmaker_contacted"] is False
    assert "operator_authorization_missing" in result["blockers"]
    assert "live_execution_implementation_not_available" in result["blockers"]
    assert result["audit_fingerprint"].startswith("sha256:")


def test_gate_stays_denied_even_if_every_external_input_is_asserted():
    authorization = LiveExecutionAuthorization(
        deployment_switch_enabled=True,
        operator_authorized=True,
        legal_integration_approved=True,
        security_review_passed=True,
        independent_safety_tests_passed=True,
        account_controls_verified=True,
        adapter_registered=True,
        authorization_reference="approval-record-2026-001",
    )
    result = evaluate_live_execution_gate(authorization)
    assert result["live_execution_permitted"] is False
    assert result["blockers"] == ["live_execution_implementation_not_available"]
    assert LIVE_EXECUTION_IMPLEMENTED is False


def test_operator_authorization_requires_audit_reference():
    with pytest.raises(ValueError, match="authorization_reference"):
        LiveExecutionAuthorization(operator_authorized=True)


def test_empty_authorization_reference_is_rejected():
    with pytest.raises(ValueError, match="non-empty"):
        LiveExecutionAuthorization(authorization_reference=" ")


def test_gate_rejects_non_boolean_flags():
    with pytest.raises(ValueError, match="must be a boolean"):
        LiveExecutionAuthorization(operator_authorized=1)


def test_gate_rejects_untyped_authorization_object():
    with pytest.raises(ValueError, match="LiveExecutionAuthorization"):
        evaluate_live_execution_gate({"operator_authorized": True})
