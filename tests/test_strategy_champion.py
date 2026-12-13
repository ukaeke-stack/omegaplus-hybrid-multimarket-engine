from datetime import datetime, timedelta, timezone
import sqlite3

import pytest

from omegaplus_engine.strategy.champion import AutoPromotionAuthorization, ChampionRegistry
from omegaplus_engine.strategy.contracts import StrategyCandidate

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
        policy_version="bounded-auto-promotion-v1",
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


def assessment(item):
    return {
        "candidate_id": item.candidate_id,
        "eligible_for_human_promotion_review": True,
        "promotion_eligible": False,
        "deployment_authorized": False,
        "assessment_fingerprint": "sha256:" + "a" * 64,
    }


def test_auto_promotion_requires_explicit_enabled_human_authorization():
    registry = ChampionRegistry()
    disabled = authorization(enabled=False)
    with pytest.raises(ValueError, match="disabled authorization"):
        registry.register_authorization(disabled, registered_at_utc=NOW)
    with pytest.raises(KeyError, match="unknown promotion authorization"):
        registry.promote(
            candidate(), assessment(candidate()),
            authorization_id=disabled.authorization_id, occurred_at_utc=NOW,
        )
    registry.close()


def test_promotion_registers_champion_snapshot_without_claiming_deployment():
    registry = ChampionRegistry()
    auth = authorization()
    registry.register_authorization(auth, registered_at_utc=NOW)
    item = candidate()
    result = registry.promote(
        item, assessment(item), authorization_id=auth.authorization_id,
        occurred_at_utc=NOW,
    )
    champion = registry.get_champion("over_2_5")
    assert result["status"] == "champion_registered_not_deployed"
    assert result["deployment_authorized"] is False
    assert champion["candidate_id"] == item.candidate_id
    assert champion["artifact_fingerprint"] == result["artifact_fingerprint"]
    assert champion["candidate"]["parameters"]["half_life_days"] == 90
    assert len(registry.list_events("over_2_5")) == 1
    registry.close()


def test_promotion_fails_closed_without_complete_evidence_gate():
    registry = ChampionRegistry()
    auth = authorization()
    registry.register_authorization(auth, registered_at_utc=NOW)
    item = candidate()
    weak = assessment(item)
    weak["eligible_for_human_promotion_review"] = False
    with pytest.raises(PermissionError, match="has not passed"):
        registry.promote(
            item, weak, authorization_id=auth.authorization_id,
            occurred_at_utc=NOW,
        )
    weak = assessment(item)
    weak["deployment_authorized"] = True
    with pytest.raises(PermissionError, match="non-deployment"):
        registry.promote(
            item, weak, authorization_id=auth.authorization_id,
            occurred_at_utc=NOW,
        )
    registry.close()


def test_market_allowlist_and_authorization_expiry_are_enforced():
    registry = ChampionRegistry()
    auth = authorization(allowed_market_ids=("btts",))
    registry.register_authorization(auth, registered_at_utc=NOW)
    with pytest.raises(PermissionError, match="market is outside"):
        registry.promote(
            candidate(), assessment(candidate()),
            authorization_id=auth.authorization_id, occurred_at_utc=NOW,
        )
    expired = authorization(
        authorization_id="expired",
        valid_from_utc=NOW - timedelta(days=10),
        expires_at_utc=NOW - timedelta(minutes=1),
    )
    registry.register_authorization(expired, registered_at_utc=NOW - timedelta(days=10))
    with pytest.raises(PermissionError, match="outside its validity"):
        registry.promote(
            candidate(), assessment(candidate()),
            authorization_id="expired", occurred_at_utc=NOW,
        )
    registry.close()


def test_promotion_rate_and_minimum_interval_limits_are_enforced():
    registry = ChampionRegistry()
    auth = authorization(max_promotions_per_30_days=1)
    registry.register_authorization(auth, registered_at_utc=NOW)
    first = candidate(90)
    registry.promote(first, assessment(first), authorization_id=auth.authorization_id, occurred_at_utc=NOW)
    second = candidate(180)
    with pytest.raises(PermissionError, match="30-day automatic promotion limit"):
        registry.promote(
            second, assessment(second), authorization_id=auth.authorization_id,
            occurred_at_utc=NOW + timedelta(days=2),
        )
    registry.close()

    registry = ChampionRegistry()
    auth = authorization(max_promotions_per_30_days=3, minimum_hours_between_promotions=48)
    registry.register_authorization(auth, registered_at_utc=NOW)
    registry.promote(first, assessment(first), authorization_id=auth.authorization_id, occurred_at_utc=NOW)
    with pytest.raises(PermissionError, match="minimum interval"):
        registry.promote(
            second, assessment(second), authorization_id=auth.authorization_id,
            occurred_at_utc=NOW + timedelta(hours=24),
        )
    registry.close()


def test_rollback_restores_previous_champion_and_appends_an_event():
    registry = ChampionRegistry()
    auth = authorization()
    registry.register_authorization(auth, registered_at_utc=NOW)
    first, second = candidate(90), candidate(180)
    registry.promote(first, assessment(first), authorization_id=auth.authorization_id, occurred_at_utc=NOW)
    registry.promote(
        second, assessment(second), authorization_id=auth.authorization_id,
        occurred_at_utc=NOW + timedelta(days=2),
    )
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


def test_rollback_requires_matching_current_champion_and_authorization():
    registry = ChampionRegistry()
    auth = authorization()
    registry.register_authorization(auth, registered_at_utc=NOW)
    item = candidate()
    registry.promote(item, assessment(item), authorization_id=auth.authorization_id, occurred_at_utc=NOW)
    with pytest.raises(ValueError, match="active champion changed"):
        registry.rollback(
            "over_2_5", authorization_id=auth.authorization_id,
            occurred_at_utc=NOW + timedelta(days=1),
            reason="stale rollback signal", expected_current_candidate_id="wrong-candidate",
        )
    registry.close()


def test_authorizations_versions_and_events_are_immutable():
    registry = ChampionRegistry()
    auth = authorization()
    registry.register_authorization(auth, registered_at_utc=NOW)
    item = candidate()
    registry.promote(item, assessment(item), authorization_id=auth.authorization_id, occurred_at_utc=NOW)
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



def test_automatic_promotion_authorization_defaults_to_disabled():
    item = AutoPromotionAuthorization(
        authorization_id="default-disabled",
        actor="accountable-operator",
        policy_version="bounded-auto-promotion-v1",
        allowed_market_ids=("over_2_5",),
        max_promotions_per_30_days=1,
        minimum_hours_between_promotions=24,
        valid_from_utc=NOW - timedelta(days=1),
        expires_at_utc=NOW + timedelta(days=30),
    )
    assert item.enabled is False
    registry = ChampionRegistry()
    with pytest.raises(ValueError, match="disabled authorization"):
        registry.register_authorization(item, registered_at_utc=NOW)
    registry.close()
