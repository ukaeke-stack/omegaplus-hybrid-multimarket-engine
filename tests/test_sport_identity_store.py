from __future__ import annotations

import hashlib
import sqlite3

import pytest

from omegaplus_engine.sports.identity import (
    CanonicalEntityIdentity,
    EntityMapping,
    ProviderEntityReference,
)
from omegaplus_engine.sports.identity_store import SportIdentityMappingStore


def make_mapping(*, external_id: str = "fixture-1", canonical_id: str = "event-1") -> EntityMapping:
    return EntityMapping(
        ProviderEntityReference("provider", "football", "event", external_id, "fixtures"),
        CanonicalEntityIdentity("football", "event", canonical_id),
        "v1",
    )


def make_store() -> SportIdentityMappingStore:
    return SportIdentityMappingStore(sqlite3.connect(":memory:"))


def propose(store: SportIdentityMappingStore, mapping: EntityMapping) -> str:
    record = store.propose(
        mapping,
        evidence_url="https://provider.example/fixtures/1",
        evidence_sha256=hashlib.sha256(b"fixture evidence").hexdigest(),
        observed_at="2026-12-23T08:00:00Z",
    )
    return record.mapping_key


def test_proposal_is_pending_and_idempotent() -> None:
    store = make_store()
    mapping = make_mapping()
    key = propose(store, mapping)
    assert store.get(key).status == "pending"
    assert propose(store, mapping) == key


@pytest.mark.parametrize(
    ("url", "digest", "timestamp"),
    [
        ("file:///tmp/evidence", "a" * 64, "2026-12-23T08:00:00Z"),
        ("https://provider.example/x", "not-a-digest", "2026-12-23T08:00:00Z"),
        ("https://provider.example/x", "a" * 64, "2026-12-23T08:00:00"),
    ],
)
def test_proposal_requires_http_evidence_digest_and_aware_time(url, digest, timestamp) -> None:
    store = make_store()
    with pytest.raises(ValueError):
        store.propose(
            make_mapping(), evidence_url=url, evidence_sha256=digest, observed_at=timestamp
        )


def test_approved_review_requires_reviewer_and_rationale() -> None:
    store = make_store()
    key = propose(store, make_mapping())
    with pytest.raises(ValueError):
        store.review(key, decision="approved", reviewer_id=" ", reviewed_at="2026-12-23T09:00:00Z", rationale="ok")
    with pytest.raises(ValueError):
        store.review(key, decision="approved", reviewer_id="reviewer", reviewed_at="2026-12-23T09:00:00Z", rationale=" ")


def test_approved_mapping_is_auditable_and_counted() -> None:
    store = make_store()
    key = propose(store, make_mapping())
    record = store.review(
        key, decision="approved", reviewer_id="human-reviewer",
        reviewed_at="2026-12-23T09:00:00Z", rationale="Provider fixture identity verified.",
    )
    assert record.status == "approved"
    assert record.reviewer_id == "human-reviewer"
    assert record.reviewed_at.startswith("2026-12-23T09:00:00")
    assert store.approved_mapping_count() == 1


def test_provider_reference_collision_cannot_be_approved_twice() -> None:
    store = make_store()
    first = propose(store, make_mapping(canonical_id="event-1"))
    second = propose(store, make_mapping(canonical_id="event-2"))
    store.review(
        first, decision="approved", reviewer_id="reviewer",
        reviewed_at="2026-12-23T09:00:00Z", rationale="Verified.",
    )
    with pytest.raises(ValueError, match="already has an approved mapping"):
        store.review(
            second, decision="approved", reviewer_id="reviewer",
            reviewed_at="2026-12-23T09:01:00Z", rationale="Conflicting candidate.",
        )


def test_reviews_are_terminal_and_append_only() -> None:
    store = make_store()
    key = propose(store, make_mapping())
    store.review(
        key, decision="rejected", reviewer_id="reviewer",
        reviewed_at="2026-12-23T09:00:00Z", rationale="Identity mismatch.",
    )
    with pytest.raises(ValueError, match="terminal review"):
        store.review(
            key, decision="approved", reviewer_id="reviewer",
            reviewed_at="2026-12-23T09:01:00Z", rationale="Changed mind.",
        )
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        store.connection.execute(
            "UPDATE identity_mapping_proposals SET canonical_id='event-2' WHERE mapping_key=?",
            (key,),
        )
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        store.connection.execute(
            "DELETE FROM identity_mapping_reviews WHERE mapping_key=?", (key,)
        )


def test_unknown_mapping_cannot_be_reviewed() -> None:
    store = make_store()
    with pytest.raises(KeyError, match="Unknown mapping proposal"):
        store.review(
            "missing", decision="approved", reviewer_id="reviewer",
            reviewed_at="2026-12-23T09:00:00Z", rationale="No proposal.",
        )
