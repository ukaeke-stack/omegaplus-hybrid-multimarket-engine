from datetime import datetime, timezone
import sqlite3

import pytest

from omegaplus_engine.data.entity_mapping_store import EntityMappingStore
from omegaplus_engine.sports.identity import (
    CanonicalEntityIdentity, EntityMapping, ProviderEntityReference,
)


def sample(canonical="club-1", version="v1"):
    ref = ProviderEntityReference("provider-a", "football", "participant", "ext-1")
    target = CanonicalEntityIdentity("football", "participant", canonical)
    return ref, EntityMapping(ref, target, version)


def test_mapping_is_quarantined_by_default_and_not_resolvable():
    ref, mapping = sample()
    store = EntityMappingStore()
    result = store.record(mapping)
    assert result["status"] == "quarantined"
    assert store.verified_mapping(ref) is None
    assert store.decisions_for_provider(ref)[0]["status"] == "quarantined"


def test_verified_mapping_requires_review_evidence():
    _, mapping = sample()
    with pytest.raises(ValueError, match="require evidence"):
        EntityMappingStore().record(mapping, status="verified")


def test_verified_mapping_is_resolvable_after_review():
    ref, mapping = sample()
    store = EntityMappingStore()
    result = store.record(
        mapping, status="verified", evidence_reference="ticket-42",
        reviewer_id="reviewer-1", reviewed_at_utc=datetime(2026, 12, 23, tzinfo=timezone.utc),
    )
    assert result["status"] == "verified"
    assert store.verified_mapping(ref) == "football:participant:club-1"

def test_conflicting_verified_target_is_quarantined_and_original_remains_active():
    ref, first = sample("club-1", "v1")
    _, second = sample("club-2", "v2")
    store = EntityMappingStore()
    kwargs = dict(status="verified", evidence_reference="ticket", reviewer_id="reviewer",
                  reviewed_at_utc=datetime(2026, 12, 23, tzinfo=timezone.utc))
    assert store.record(first, **kwargs)["status"] == "verified"
    assert store.record(second, **kwargs)["status"] == "quarantined"
    assert store.verified_mapping(ref) == "football:participant:club-1"


def test_mapping_decisions_are_append_only():
    ref, mapping = sample()
    store = EntityMappingStore()
    store.record(mapping)
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        store._db.execute("UPDATE entity_mapping_decisions SET status='verified'")
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        store._db.execute("DELETE FROM entity_mapping_decisions")


def test_rejects_naive_review_timestamp():
    _, mapping = sample()
    with pytest.raises(ValueError, match="timezone-aware"):
        EntityMappingStore().record(
            mapping, status="verified", evidence_reference="ticket",
            reviewer_id="reviewer", reviewed_at_utc=datetime(2026, 12, 23),
        )


def test_invalid_status_fails_closed():
    _, mapping = sample()
    with pytest.raises(ValueError, match="status"):
        EntityMappingStore().record(mapping, status="active")


def test_persistent_store_reopens(tmp_path):
    ref, mapping = sample()
    path = tmp_path / "mapping.sqlite"
    store = EntityMappingStore(path)
    store.record(mapping)
    store.close()
    reopened = EntityMappingStore(path)
    assert reopened.decisions_for_provider(ref)[0]["status"] == "quarantined"
    reopened.close()



def test_same_provider_external_id_is_isolated_across_sports():
    store = EntityMappingStore()
    football_ref = ProviderEntityReference(
        "shared-provider", "football", "participant", "entity-17", "global"
    )
    basketball_ref = ProviderEntityReference(
        "shared-provider", "basketball", "participant", "entity-17", "global"
    )
    football_mapping = EntityMapping(
        football_ref,
        CanonicalEntityIdentity("football", "participant", "football-club-17"),
        "v1",
    )
    basketball_mapping = EntityMapping(
        basketball_ref,
        CanonicalEntityIdentity("basketball", "participant", "basketball-team-17"),
        "v1",
    )
    review = {
        "status": "verified",
        "evidence_reference": "source-record-17",
        "reviewer_id": "reviewer-1",
        "reviewed_at_utc": datetime(2026, 12, 23, tzinfo=timezone.utc),
    }

    assert store.record(football_mapping, **review)["status"] == "verified"
    assert store.record(basketball_mapping, **review)["status"] == "verified"
    assert store.verified_mapping(football_ref) == "football:participant:football-club-17"
    assert store.verified_mapping(basketball_ref) == "basketball:participant:basketball-team-17"
    assert football_ref.key != basketball_ref.key
    store.close()
