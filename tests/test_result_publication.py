from datetime import datetime, timedelta, timezone
import sqlite3

import pytest

from omegaplus_engine.data.conflict_review_queue import ConflictReviewQueue
from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.match_identity import MatchIdentityCrosswalk
from omegaplus_engine.data.observation_reconciliation import ConflictValue, ObservationConflict
from omegaplus_engine.data.observation_store import MatchObservationStore
from omegaplus_engine.data.result_publication import VerifiedResultPublicationGate
from omegaplus_engine.data.results_verification import ResultSourceTrustPolicy, reconcile_result_sources
from omegaplus_engine.data.source_registry import DataSource

UTC = timezone.utc
KICKOFF = datetime(2026, 12, 1, 15, 0, tzinfo=UTC)
NOW = KICKOFF + timedelta(hours=3)
CANONICAL = "canonical-match-1"


def consensus(home_goals=2):
    rows = [
        MatchRecord(CANONICAL, KICKOFF, "Premier Division", "Home FC", "Away FC", home_goals, 1, "provider-a", NOW),
        MatchRecord(CANONICAL, KICKOFF, "Premier Division", "Home FC", "Away FC", home_goals, 1, "provider-b", NOW),
    ]
    return reconcile_result_sources(rows, ResultSourceTrustPolicy(frozenset({"provider-a", "provider-b"})))


def policy():
    return ResultSourceTrustPolicy(frozenset({"provider-a", "provider-b"}))


def registry():
    return {
        source_id: DataSource(source_id, source_id, "official_api", enabled=True)
        for source_id in ("provider-a", "provider-b")
    }


def seed_observations(store, home_goals=2):
    for source_id, external_id in (("provider-a", "a-100"), ("provider-b", "b-200")):
        store.append(
            source_id=source_id, entity_type="result", external_match_id=external_id,
            observed_at_utc=NOW, idempotency_key=f"result:{source_id}:{home_goals}",
            payload={
                "status": "finished", "competition": "Premier Division",
                "home_team": "Home FC", "away_team": "Away FC",
                "kickoff_utc": KICKOFF.isoformat().replace("+00:00", "Z"),
                "home_goals": home_goals, "away_goals": 1,
            },
        )


def crosswalk(db):
    value = MatchIdentityCrosswalk(db)
    candidate = value.propose_link(
        left_source_id="provider-a", left_external_match_id="a-100",
        right_source_id="provider-b", right_external_match_id="b-200",
        rationale="same competition fixture and kickoff",
        evidence_reference="evidence:fixture-1", proposed_at_utc=NOW,
        idempotency_key="candidate-1",
    )
    value.decide(candidate.candidate_id, status="approved", reviewer="reviewer-1",
                 evidence_reference="evidence:approved-1", decided_at_utc=NOW,
                 canonical_match_id=CANONICAL)
    return value


def resources(tmp_path):
    return (
        VerifiedResultPublicationGate(tmp_path / "pub.sqlite"),
        ConflictReviewQueue(tmp_path / "conflicts.sqlite"),
        MatchObservationStore(tmp_path / "observations.sqlite"),
        crosswalk(tmp_path / "identity.sqlite"),
    )


def test_publication_requires_consensus_sources_registry_identity_and_latest_observations(tmp_path):
    gate, conflicts, observations, identities = resources(tmp_path)
    try:
        seed_observations(observations)
        receipt = gate.publish(
            consensus(), source_identities={"provider-a": "a-100", "provider-b": "b-200"},
            source_registry=registry(), trust_policy=policy(), identity_crosswalk=identities,
            conflict_queue=conflicts, observation_store=observations, published_at_utc=NOW,
        )
        assert receipt["canonical_match_id"] == CANONICAL
        assert receipt["payload"]["fixture"]["home_goals"] == 2
        assert len(receipt["payload"]["latest_observations"]) == 2
        assert gate.get(CANONICAL) == receipt
    finally:
        gate.close(); conflicts.close(); observations.close(); identities.close()


def test_publication_fails_closed_for_unregistered_disabled_or_unmapped_source(tmp_path):
    gate, conflicts, observations, identities = resources(tmp_path)
    try:
        seed_observations(observations)
        args = dict(
            consensus=consensus(),
            source_identities={"provider-a": "a-100", "provider-b": "b-200"},
            source_registry=registry(), trust_policy=policy(), identity_crosswalk=identities,
            conflict_queue=conflicts, observation_store=observations, published_at_utc=NOW,
        )
        with pytest.raises(PermissionError, match="not registered"):
            gate.publish(**{**args, "source_registry": {"provider-a": registry()["provider-a"]}})
        disabled = registry()
        disabled["provider-b"] = DataSource("provider-b", "provider-b", "official_api", enabled=False)
        with pytest.raises(PermissionError, match="disabled"):
            gate.publish(**{**args, "source_registry": disabled})
        with pytest.raises(PermissionError, match="not actively approved"):
            gate.publish(**{**args, "source_identities": {"provider-a": "wrong", "provider-b": "b-200"}})
    finally:
        gate.close(); conflicts.close(); observations.close(); identities.close()


def test_latest_observation_must_be_finished_and_match_consensus(tmp_path):
    gate, conflicts, observations, identities = resources(tmp_path)
    try:
        seed_observations(observations, home_goals=1)
        args = dict(
            source_identities={"provider-a": "a-100", "provider-b": "b-200"},
            source_registry=registry(), trust_policy=policy(), identity_crosswalk=identities,
            conflict_queue=conflicts, observation_store=observations, published_at_utc=NOW,
        )
        with pytest.raises(ValueError, match="does not match its source observation"):
            gate.publish(consensus(home_goals=2), **args)
    finally:
        gate.close(); conflicts.close(); observations.close(); identities.close()


def test_unresolved_conflict_blocks_publication_even_with_consensus(tmp_path):
    gate, conflicts, observations, identities = resources(tmp_path)
    try:
        seed_observations(observations)
        conflicts.record(ObservationConflict(
            CANONICAL, "result", "home_goals",
            (ConflictValue("provider-a", "a-100", 1, 2), ConflictValue("provider-b", "b-200", 2, 1)),
        ), detected_at_utc=NOW)
        with pytest.raises(ValueError, match="unresolved observation conflicts block publication"):
            gate.publish(
                consensus(), source_identities={"provider-a": "a-100", "provider-b": "b-200"},
                source_registry=registry(), trust_policy=policy(), identity_crosswalk=identities,
                conflict_queue=conflicts, observation_store=observations, published_at_utc=NOW,
            )
    finally:
        gate.close(); conflicts.close(); observations.close(); identities.close()


def test_publication_is_idempotent_and_rejects_different_result_for_same_match(tmp_path):
    gate, conflicts, observations, identities = resources(tmp_path)
    try:
        seed_observations(observations)
        args = dict(
            source_identities={"provider-a": "a-100", "provider-b": "b-200"},
            source_registry=registry(), trust_policy=policy(), identity_crosswalk=identities,
            conflict_queue=conflicts, observation_store=observations, published_at_utc=NOW,
        )
        first = gate.publish(consensus(), **args)
        assert gate.publish(consensus(), **args) == first
        seed_observations(observations, home_goals=3)
        with pytest.raises(ValueError, match="different result is already published"):
            gate.publish(consensus(home_goals=3), **args)
    finally:
        gate.close(); conflicts.close(); observations.close(); identities.close()


def test_publication_receipts_are_immutable_and_timestamp_must_be_aware(tmp_path):
    gate, conflicts, observations, identities = resources(tmp_path)
    try:
        seed_observations(observations)
        args = dict(
            source_identities={"provider-a": "a-100", "provider-b": "b-200"},
            source_registry=registry(), trust_policy=policy(), identity_crosswalk=identities,
            conflict_queue=conflicts, observation_store=observations, published_at_utc=NOW,
        )
        with pytest.raises(ValueError, match="timezone-aware"):
            gate.publish(consensus(), **{**args, "published_at_utc": datetime(2026, 12, 1)})
        gate.publish(consensus(), **args)
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            gate._db.execute("DELETE FROM verified_result_publications")
    finally:
        gate.close(); conflicts.close(); observations.close(); identities.close()
