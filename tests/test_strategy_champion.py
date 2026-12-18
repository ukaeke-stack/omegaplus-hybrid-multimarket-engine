from datetime import datetime, timedelta, timezone
import hashlib
import json
import sqlite3

import pytest

import omegaplus_engine.strategy.champion as champion_module
from omegaplus_engine.strategy.champion import AutoPromotionAuthorization, ChampionRegistry
from omegaplus_engine.strategy.contracts import StrategyCandidate
from omegaplus_engine.strategy.market_eligibility import MarketEligibilityRegistry

UTC = timezone.utc
NOW = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)


def candidate(half_life=90):
    return StrategyCandidate(
        market_id="over_2_5",
        strategy_family="poisson_decay",
        parameters={"half_life_days": half_life, "prior_strength": 8},
        code_version="git:champion-test",
        hypothesis=f"Champion candidate with half-life {half_life}.",
    )


def authorization(**overrides):
    values = dict(
        authorization_id="auto-promotion-v1",
        actor="accountable-operator",
        policy_version="research-policy-v1",
        allowed_market_ids=("over_2_5",),
        max_promotions_per_30_days=3,
        minimum_hours_between_promotions=24,
        valid_from_utc=NOW - timedelta(days=1),
        expires_at_utc=NOW + timedelta(days=90),
        enabled=True,
        allow_automatic_rollback=True,
    )
    values.update(overrides)
    return AutoPromotionAuthorization(**values)


def seal(payload):
    result = dict(payload)
    result.pop("assessment_fingerprint", None)
    result["assessment_fingerprint"] = "sha256:" + hashlib.sha256(
        json.dumps(result, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    ).hexdigest()
    return result


def assessment(item, experiment_id="experiment_verified_test"):
    return seal({
        "candidate_id": item.candidate_id,
        "market_id": item.market_id,
        "candidate_artifact_fingerprint": item.artifact_fingerprint,
        "eligible_for_human_promotion_review": True,
        "promotion_eligible": False,
        "deployment_authorized": False,
        "fixture_partition_verified": True,
        "fixture_partition_fingerprint": "sha256:" + "b" * 64,
        "experiment_id": experiment_id,
        "research_artifact_id": "evaluation_" + "c" * 24,
        "research_artifact_fingerprint": "sha256:" + "d" * 64,
        "research_evidence_fingerprint": "sha256:" + "e" * 64,
        "policy_version": "research-policy-v1",
        "reasons": [],
    })


def promote(registry, item, auth, when, monkeypatch, assessment_override=None, eligibility_registry=None):
    experiment_id = "experiment_verified_test"
    verified = assessment_override or assessment(item, experiment_id)
    calls = []

    def verify(experiment_registry, requested_id, holdout, shadow, policy, partitions):
        calls.append((experiment_registry, requested_id, holdout, shadow, policy, partitions))
        return verified

    monkeypatch.setattr(
        champion_module, "assess_registered_promotion_eligibility_with_partitions", verify
    )
    marker = object()
    owns_eligibility_registry = eligibility_registry is None
    if eligibility_registry is None:
        eligibility_registry = MarketEligibilityRegistry()
        evidence = verified["assessment_fingerprint"]
        eligibility_registry.set_state(item.market_id, "awaiting_human_approval",
            reason="evidence ready", actor="research-operator", occurred_at_utc=when,
            evidence_fingerprint=evidence)
        eligibility_registry.set_state(item.market_id, "approved", reason="reviewed",
            actor="named-reviewer", occurred_at_utc=when, evidence_fingerprint=evidence)
    try:
        result = registry.promote_from_registered_evidence(
            item,
        experiment_registry=marker,
        experiment_id=experiment_id,
        holdout=object(),
        shadow_ledger=object(),
        policy=object(),
        partitions=object(),
        eligibility_registry=eligibility_registry,
        authorization_id=auth.authorization_id,
        occurred_at_utc=when,
        )
    finally:
        if owns_eligibility_registry:
            eligibility_registry.close()
    assert calls and calls[0][0] is marker and calls[0][1] == experiment_id
    return result


def test_auto_promotion_requires_explicit_enabled_human_authorization(monkeypatch):
    registry = ChampionRegistry()
    disabled = authorization(enabled=False)
    with pytest.raises(ValueError, match="disabled authorization"):
        registry.register_authorization(disabled, registered_at_utc=NOW)
    with pytest.raises(KeyError, match="unknown promotion authorization"):
        promote(registry, candidate(), disabled, NOW, monkeypatch)
    registry.close()


def test_direct_caller_assembled_assessment_is_rejected():
    registry = ChampionRegistry()
    with pytest.raises(PermissionError, match="direct assessment mappings are disabled"):
        registry.promote(
            candidate(), assessment(candidate()),
            authorization_id="anything", occurred_at_utc=NOW,
        )
    registry.close()


def test_promotion_registers_verified_champion_snapshot_without_deployment(monkeypatch):
    registry = ChampionRegistry()
    auth = authorization()
    registry.register_authorization(auth, registered_at_utc=NOW)
    item = candidate()
    result = promote(registry, item, auth, NOW, monkeypatch)
    champion = registry.get_champion("over_2_5")
    assert result["status"] == "champion_registered_not_deployed"
    assert result["deployment_authorized"] is False
    assert champion["candidate_id"] == item.candidate_id
    assert champion["artifact_fingerprint"] == result["artifact_fingerprint"]
    assert champion["candidate"]["parameters"]["half_life_days"] == 90
    assert len(registry.list_events("over_2_5")) == 1
    registry.close()


def test_promotion_fails_closed_without_complete_evidence_gate(monkeypatch):
    registry = ChampionRegistry()
    auth = authorization()
    registry.register_authorization(auth, registered_at_utc=NOW)
    item = candidate()
    weak = assessment(item)
    weak["eligible_for_human_promotion_review"] = False
    weak = seal(weak)
    with pytest.raises(PermissionError, match="has not passed"):
        promote(registry, item, auth, NOW, monkeypatch, weak)
    weak = assessment(item)
    weak["deployment_authorized"] = True
    weak = seal(weak)
    with pytest.raises(PermissionError, match="non-deployment"):
        promote(registry, item, auth, NOW, monkeypatch, weak)
    registry.close()


def test_candidate_artifact_must_match_registered_evidence(monkeypatch):
    registry = ChampionRegistry()
    auth = authorization()
    registry.register_authorization(auth, registered_at_utc=NOW)
    item = candidate()
    weak = assessment(item)
    weak["candidate_artifact_fingerprint"] = "sha256:" + "f" * 64
    weak = seal(weak)
    with pytest.raises(ValueError, match="exact candidate artifact"):
        promote(registry, item, auth, NOW, monkeypatch, weak)
    registry.close()


def test_market_allowlist_and_authorization_expiry_are_enforced(monkeypatch):
    registry = ChampionRegistry()
    auth = authorization(allowed_market_ids=("btts",))
    registry.register_authorization(auth, registered_at_utc=NOW)
    with pytest.raises(PermissionError, match="market is outside"):
        promote(registry, candidate(), auth, NOW, monkeypatch)
    expired = authorization(
        authorization_id="expired",
        valid_from_utc=NOW - timedelta(days=10),
        expires_at_utc=NOW - timedelta(minutes=1),
    )
    registry.register_authorization(expired, registered_at_utc=NOW - timedelta(days=10))
    with pytest.raises(PermissionError, match="outside its validity"):
        promote(registry, candidate(), expired, NOW, monkeypatch)
    registry.close()


def test_promotion_rate_and_minimum_interval_limits_are_enforced(monkeypatch):
    registry = ChampionRegistry()
    auth = authorization(max_promotions_per_30_days=1)
    registry.register_authorization(auth, registered_at_utc=NOW)
    first = candidate(90)
    promote(registry, first, auth, NOW, monkeypatch)
    second = candidate(180)
    with pytest.raises(PermissionError, match="30-day automatic promotion limit"):
        promote(registry, second, auth, NOW + timedelta(days=2), monkeypatch)
    registry.close()

    registry = ChampionRegistry()
    auth = authorization(max_promotions_per_30_days=3, minimum_hours_between_promotions=48)
    registry.register_authorization(auth, registered_at_utc=NOW)
    promote(registry, first, auth, NOW, monkeypatch)
    with pytest.raises(PermissionError, match="minimum interval"):
        promote(registry, second, auth, NOW + timedelta(hours=24), monkeypatch)
    registry.close()


def test_rollback_restores_previous_champion_and_appends_an_event(monkeypatch):
    registry = ChampionRegistry()
    auth = authorization()
    registry.register_authorization(auth, registered_at_utc=NOW)
    first, second = candidate(90), candidate(180)
    promote(registry, first, auth, NOW, monkeypatch)
    promote(registry, second, auth, NOW + timedelta(days=2), monkeypatch)
    result = registry.rollback(
        "over_2_5", authorization_id=auth.authorization_id,
        occurred_at_utc=NOW + timedelta(days=3),
        reason="Shadow monitor detected sustained degradation.",
        expected_current_candidate_id=second.candidate_id,
    )
    assert result["restored_candidate_id"] == first.candidate_id
    assert result["deployment_authorized"] is False
    assert registry.get_champion("over_2_5")["candidate_id"] == first.candidate_id
    assert [event["event_type"] for event in registry.list_events("over_2_5")] == [
        "promotion", "promotion", "rollback"
    ]
    registry.close()


def test_rollback_requires_matching_current_champion_and_authorization(monkeypatch):
    registry = ChampionRegistry()
    auth = authorization()
    registry.register_authorization(auth, registered_at_utc=NOW)
    item = candidate()
    promote(registry, item, auth, NOW, monkeypatch)
    with pytest.raises(ValueError, match="active champion changed"):
        registry.rollback(
            "over_2_5", authorization_id=auth.authorization_id,
            occurred_at_utc=NOW + timedelta(days=1),
            reason="stale rollback signal", expected_current_candidate_id="wrong-candidate",
        )
    registry.close()


def test_authorizations_versions_and_events_are_immutable(monkeypatch):
    registry = ChampionRegistry()
    auth = authorization()
    registry.register_authorization(auth, registered_at_utc=NOW)
    item = candidate()
    promote(registry, item, auth, NOW, monkeypatch)
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        registry._connection.execute("DELETE FROM champion_events")
    with pytest.raises(sqlite3.IntegrityError, match="immutable"):
        registry._connection.execute("UPDATE champion_versions SET candidate_id='changed'")
    with pytest.raises(sqlite3.IntegrityError, match="immutable"):
        registry._connection.execute("UPDATE promotion_authorizations SET payload_json='{}'")
    registry.close()


def test_authorization_market_allowlist_rejects_invalid_and_duplicate_values():
    with pytest.raises(ValueError, match="non-empty market IDs"):
        authorization(allowed_market_ids=("over_2_5", ""))
    with pytest.raises(ValueError, match="must not contain duplicates"):
        authorization(allowed_market_ids=("over_2_5", "over_2_5"))
    with pytest.raises(ValueError, match="iterable of market IDs"):
        authorization(allowed_market_ids=None)



def test_auto_promotion_authorization_is_disabled_by_default():
    item = AutoPromotionAuthorization(
        authorization_id="default-disabled",
        actor="accountable-operator",
        policy_version="research-policy-v1",
        allowed_market_ids=("over_2_5",),
        max_promotions_per_30_days=3,
        minimum_hours_between_promotions=24,
        valid_from_utc=NOW - timedelta(days=1),
        expires_at_utc=NOW + timedelta(days=90),
    )
    assert item.enabled is False
    registry = ChampionRegistry()
    with pytest.raises(ValueError, match="disabled authorization"):
        registry.register_authorization(item, registered_at_utc=NOW)
    registry.close()


def test_champion_promotion_fails_closed_for_unapproved_market(monkeypatch):
    registry = ChampionRegistry()
    auth = authorization()
    registry.register_authorization(auth, registered_at_utc=NOW)
    blocked = MarketEligibilityRegistry()
    with pytest.raises(PermissionError, match="market is not approved"):
        promote(registry, candidate(), auth, NOW, monkeypatch, eligibility_registry=blocked)
    assert registry.get_champion("over_2_5") is None
    blocked.close()
    registry.close()


def test_champion_promotion_requires_approval_for_exact_assessment_fingerprint(monkeypatch):
    registry = ChampionRegistry()
    auth = authorization()
    registry.register_authorization(auth, registered_at_utc=NOW)
    item = candidate()
    blocked_by_fingerprint = MarketEligibilityRegistry()
    wrong = "sha256:" + "f" * 64
    blocked_by_fingerprint.set_state(item.market_id, "awaiting_human_approval",
        reason="package reviewed", actor="research-operator", occurred_at_utc=NOW,
        evidence_fingerprint=wrong)
    blocked_by_fingerprint.set_state(item.market_id, "approved", reason="approved package",
        actor="named-reviewer", occurred_at_utc=NOW, evidence_fingerprint=wrong)
    with pytest.raises(PermissionError, match="does not bind this exact promotion assessment"):
        promote(registry, item, auth, NOW, monkeypatch, eligibility_registry=blocked_by_fingerprint)
    assert registry.get_champion("over_2_5") is None
    blocked_by_fingerprint.close()
    registry.close()


def test_champion_promotion_rejects_assessment_for_different_market(monkeypatch):
    registry = ChampionRegistry()
    auth = authorization()
    registry.register_authorization(auth, registered_at_utc=NOW)
    item = candidate()
    mismatched = assessment(item)
    mismatched["market_id"] = "btts"
    mismatched = seal(mismatched)
    with pytest.raises(ValueError, match="market does not match"):
        promote(registry, item, auth, NOW, monkeypatch, mismatched)
    assert registry.get_champion("over_2_5") is None
    registry.close()


def test_authorization_policy_version_must_match_registered_evidence(monkeypatch):
    registry = ChampionRegistry()
    auth = authorization(policy_version="different-policy")
    registry.register_authorization(auth, registered_at_utc=NOW)
    item = candidate()
    weak = assessment(item)
    weak["policy_version"] = "research-policy-v1"
    weak = seal(weak)
    with pytest.raises(PermissionError, match="policy version does not match"):
        promote(registry, item, auth, NOW, monkeypatch, weak)
    assert registry.get_champion("over_2_5") is None
    registry.close()
