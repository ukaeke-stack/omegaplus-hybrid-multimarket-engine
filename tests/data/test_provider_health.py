from datetime import datetime, timezone

import pytest

from omegaplus_engine.data.provider_health import (
    IncidentKind, ProviderHealthState, ProviderIncident, RecoveryApproval,
    assess_provider_health, incident_fingerprint, validate_recovery,
)
from omegaplus_engine.data.source_provenance import ProviderObservation, RetrievalOutcome

NOW = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)


def incident(kind=IncidentKind.DATA_CONFLICT, incident_id="inc-1", source_id="p"):
    return ProviderIncident(incident_id, source_id, kind, NOW, "evidence:case-1", "conflict_detected")


def approval(successes=5):
    return RecoveryApproval("p", NOW, "reviewer:42", "evidence:recovery-1", successes)


def test_conflict_incident_quarantines_without_access_change():
    rows = [ProviderObservation("p", NOW, RetrievalOutcome.SUCCESS) for _ in range(20)]
    result = assess_provider_health(rows, [incident()])["p"]
    assert result["health_state"] == ProviderHealthState.QUARANTINED.value
    assert result["access_change_performed"] is False


def test_permanent_failure_degrades_provider():
    rows = [ProviderObservation("p", NOW, RetrievalOutcome.SUCCESS) for _ in range(20)]
    result = assess_provider_health(rows, [incident(IncidentKind.PERMANENT_FAILURE)])["p"]
    assert result["health_state"] == ProviderHealthState.DEGRADED.value


def test_insufficient_observations_never_claim_healthy():
    rows = [ProviderObservation("p", NOW, RetrievalOutcome.SUCCESS)]
    assert assess_provider_health(rows)["p"]["health_state"] == ProviderHealthState.UNKNOWN.value


def test_incident_fingerprint_is_order_independent_and_rejects_duplicates():
    first, second = incident(), incident(IncidentKind.PERMANENT_FAILURE, "inc-2")
    assert incident_fingerprint([first, second]) == incident_fingerprint([second, first])
    with pytest.raises(ValueError, match="duplicate"):
        incident_fingerprint([first, first])


def test_recovery_requires_quorum_and_explicit_reviewer_evidence():
    pending = validate_recovery(ProviderHealthState.QUARANTINED, approval(3), source_id="p")
    assert pending["approved"] is False
    assert pending["resulting_health_state"] == ProviderHealthState.RECOVERY_PENDING.value
    approved = validate_recovery(ProviderHealthState.QUARANTINED, approval(5), source_id="p")
    assert approved["approved"] is True
    assert approved["resulting_health_state"] == ProviderHealthState.RECOVERED_REVIEWED.value
    assert approved["access_change_performed"] is False


def test_recovery_cannot_be_used_for_unknown_or_healthy_source():
    for state in (ProviderHealthState.UNKNOWN, ProviderHealthState.HEALTHY):
        with pytest.raises(ValueError, match="recovery review"):
            validate_recovery(state, approval(), source_id="p")


def test_recovery_approval_requires_evidence_and_positive_success_count():
    with pytest.raises(ValueError, match="reviewer_ref"):
        RecoveryApproval("p", NOW, "", "evidence:1", 5)
    with pytest.raises(ValueError, match="positive integer"):
        RecoveryApproval("p", NOW, "reviewer:1", "evidence:1", 0)


def test_recovery_approval_cannot_be_reused_for_another_source():
    with pytest.raises(ValueError, match="does not match"):
        validate_recovery(ProviderHealthState.QUARANTINED, approval(), source_id="other-provider")
