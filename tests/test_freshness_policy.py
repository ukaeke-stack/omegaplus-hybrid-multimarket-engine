from datetime import datetime,timedelta,timezone
import pytest
from omegaplus_engine.operations.freshness_policy import FreshnessPolicy,FreshnessPolicyRegistry
from omegaplus_engine.operations.status import StatusObservation
NOW=datetime(2026,12,24,9,0,tzinfo=timezone.utc)
SCOPE={"sport_id":"football","provider_id":"provider-a"}
def policy(**kw):
 d={"policy_id":"provider-a-fixture-poll","version":1,"source":"provider-a-poller","operation":"fixture_poll","scope":SCOPE,"freshness_seconds":420,"valid_from_utc":NOW-timedelta(days=1),"evidence_ref":"measurement:cadence-1"};d.update(kw);return FreshnessPolicy(**d)
def obs():
 return StatusObservation(source="provider-a-poller",scope=SCOPE,status="healthy",observed_at_utc=NOW-timedelta(seconds=421),freshness_seconds=900,evidence_ref="poll:1")
def test_exact_policy_overrides_caller_threshold_and_labels_provisional():
 r=FreshnessPolicyRegistry([policy()]).render(obs(),operation="fixture_poll",now_utc=NOW)
 assert r["status"]=="stale" and r["freshness_seconds"]==420
 assert r["freshness_policy"]["status"]=="provisional"
@pytest.mark.parametrize("kwargs",[{"source":"other"},{"operation":"result_poll"},{"scope":{"sport_id":"football"}}])
def test_no_cross_source_operation_or_scope_fallback(kwargs):
 d={"source":"provider-a-poller","operation":"fixture_poll","scope":SCOPE};d.update(kwargs)
 with pytest.raises(LookupError,match="no active"): FreshnessPolicyRegistry([policy()]).resolve(**d,at_utc=NOW)
def test_no_default_policy():
 with pytest.raises(LookupError): FreshnessPolicyRegistry().resolve(source="provider-a-poller",operation="fixture_poll",scope=SCOPE,at_utc=NOW)
def test_validity_window_is_enforced():
 p=policy(valid_from_utc=NOW+timedelta(seconds=1))
 with pytest.raises(LookupError): FreshnessPolicyRegistry([p]).resolve(source=p.source,operation=p.operation,scope=SCOPE,at_utc=NOW)
def test_ambiguous_active_policy_fails_closed():
 with pytest.raises(LookupError,match="ambiguous"): FreshnessPolicyRegistry([policy(),policy(policy_id="second")]).resolve(source="provider-a-poller",operation="fixture_poll",scope=SCOPE,at_utc=NOW)
def test_approved_policy_requires_approval_evidence():
 with pytest.raises(ValueError,match="approved_by"): policy(policy_status="approved")
 assert policy(policy_status="approved",approved_by="ops-owner",approval_ref="change:42").policy_status=="approved"
def test_provisional_cannot_claim_approval():
 with pytest.raises(ValueError,match="cannot carry approval"): policy(approved_by="someone",approval_ref="approval:1")
@pytest.mark.parametrize("v",[0,-1,True,1.5,"60"])
def test_threshold_validation(v):
 with pytest.raises(ValueError): policy(freshness_seconds=v)
def test_timestamps_require_timezone_and_ordered_window():
 with pytest.raises(ValueError,match="timezone-aware"): policy(valid_from_utc=datetime(2026,12,24,8))
 with pytest.raises(ValueError,match="later than"): policy(valid_until_utc=NOW-timedelta(days=2))
def test_scope_is_snapshotted():
 s=dict(SCOPE);p=policy(scope=s);s["provider_id"]="changed";assert p.scope["provider_id"]=="provider-a"

def test_policy_scope_cannot_be_mutated_after_construction():
 p=policy()
 with pytest.raises(TypeError):
  p.scope["provider_id"]="other"
 assert p.scope["provider_id"]=="provider-a"


@pytest.mark.parametrize("value", [None, True, 1, [], {}])
def test_policy_status_rejects_non_string_values(value):
    with pytest.raises(ValueError, match="policy_status"):
        policy(policy_status=value)


@pytest.mark.parametrize(
    "scope",
    [
        {},
        {"provider_id": ""},
        {"provider_id": None},
        {1: "provider-a"},
        {"provider_id": ["provider-a"]},
    ],
)
def test_policy_scope_rejects_malformed_values(scope):
    with pytest.raises(ValueError, match="scope"):
        policy(scope=scope)


@pytest.mark.parametrize(
    "scope",
    [
        {},
        {"provider_id": ""},
        {"provider_id": None},
        {1: "provider-a"},
        {"provider_id": ["provider-a"]},
    ],
)
def test_resolve_rejects_malformed_requested_scope(scope):
    with pytest.raises(ValueError, match="scope"):
        FreshnessPolicyRegistry([policy()]).resolve(
            source="provider-a-poller",
            operation="fixture_poll",
            scope=scope,
            at_utc=NOW,
        )


@pytest.mark.parametrize("source", [None, "", "  ", 1])
def test_resolve_rejects_invalid_source(source):
    with pytest.raises(ValueError, match="source"):
        FreshnessPolicyRegistry([policy()]).resolve(
            source=source,
            operation="fixture_poll",
            scope=SCOPE,
            at_utc=NOW,
        )


@pytest.mark.parametrize("operation", [None, "", "  ", []])
def test_resolve_rejects_invalid_operation(operation):
    with pytest.raises(ValueError, match="operation"):
        FreshnessPolicyRegistry([policy()]).resolve(
            source="provider-a-poller",
            operation=operation,
            scope=SCOPE,
            at_utc=NOW,
        )


def test_registry_rejects_non_policy_entries():
    with pytest.raises(TypeError, match="FreshnessPolicy"):
        FreshnessPolicyRegistry([object()])


def test_registry_rejects_duplicate_policy_identity_and_version():
    with pytest.raises(ValueError, match="duplicate"):
        FreshnessPolicyRegistry([policy(), policy()])
