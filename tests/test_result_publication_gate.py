from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.data.conflict_review_queue import ConflictReviewQueue
from omegaplus_engine.data.observation_store import MatchObservationStore
from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.results_verification import ResultSourceTrustPolicy
from omegaplus_engine.data.result_publication_gate import (
    ResultPublicationBlocked,
    verify_result_for_publication,
)

T0 = datetime(2026, 12, 16, 14, 0, tzinfo=timezone.utc)


def records():
    return (
        MatchRecord("provider-a-match", T0 - timedelta(hours=2), "League", "Home", "Away", 2, 1, "provider-a", T0),
        MatchRecord("provider-b-match", T0 - timedelta(hours=2), "League", "Home", "Away", 2, 1, "provider-b", T0),
    )


def mappings():
    return {
        ("provider-a", "provider-a-match"): "canonical-1",
        ("provider-b", "provider-b-match"): "canonical-1",
    }


def observations(store, away_a=1, away_b=1):
    return (
        store.append(source_id="provider-a", entity_type="result", external_match_id="provider-a-match", observed_at_utc=T0, idempotency_key=f"a-{away_a}", payload={"status":"finished","home_goals":2,"away_goals":away_a}),
        store.append(source_id="provider-b", entity_type="result", external_match_id="provider-b-match", observed_at_utc=T0, idempotency_key=f"b-{away_b}", payload={"status":"finished","home_goals":2,"away_goals":away_b}),
    )


def run_gate(records_, obs, queue, *, ids=None, policy=None):
    return verify_result_for_publication(
        records_, canonical_match_id="canonical-1",
        approved_canonical_ids=ids or mappings(), observations=obs,
        trust_policy=policy or ResultSourceTrustPolicy(frozenset({"provider-a", "provider-b"})),
        conflict_queue=queue, checked_at_utc=T0 + timedelta(minutes=5),
    )


def test_publishes_only_when_identity_trust_and_consensus_pass(tmp_path):
    with MatchObservationStore(tmp_path / "obs.sqlite") as store, ConflictReviewQueue(tmp_path / "review.sqlite") as queue:
        obs = observations(store)
        result = run_gate(records(), obs, queue)
        assert result.match_record.match_id == "canonical-1"
        assert result.match_record.home_goals == 2
        assert result.match_record.away_goals == 1
        assert result.source_ids == ("provider-a", "provider-b")


def test_unapproved_or_mismatched_identity_blocks(tmp_path):
    with MatchObservationStore(tmp_path / "obs.sqlite") as store, ConflictReviewQueue(tmp_path / "review.sqlite") as queue:
        obs = observations(store)
        with pytest.raises(ResultPublicationBlocked, match="identity is not approved"):
            run_gate(records(), obs, queue, ids={("provider-a", "provider-a-match"):"canonical-1"})


def test_untrusted_source_blocks(tmp_path):
    with MatchObservationStore(tmp_path / "obs.sqlite") as store, ConflictReviewQueue(tmp_path / "review.sqlite") as queue:
        original = records()
        untrusted = replace(original[1], match_id="provider-c-match", source="provider-c")
        obs = observations(store)
        ids = mappings() | {("provider-c", "provider-c-match"): "canonical-1"}
        with pytest.raises(ResultPublicationBlocked, match="untrusted result sources"):
            run_gate((original[0], untrusted), obs, queue, ids=ids)


def test_current_observation_conflict_is_persisted_and_blocks(tmp_path):
    with MatchObservationStore(tmp_path / "obs.sqlite") as store, ConflictReviewQueue(tmp_path / "review.sqlite") as queue:
        obs = observations(store, away_a=1, away_b=0)
        with pytest.raises(ResultPublicationBlocked, match="current source observations still disagree"):
            run_gate(records(), obs, queue)
        items = queue.list_conflicts(blocking_only=True)
        assert len(items) == 1
        assert items[0]["snapshot"]["field"] == "away_goals"


def test_reviewed_conflict_does_not_override_independent_consensus(tmp_path):
    with MatchObservationStore(tmp_path / "obs.sqlite") as store, ConflictReviewQueue(tmp_path / "review.sqlite") as queue:
        obs = observations(store, away_a=1, away_b=0)
        with pytest.raises(ResultPublicationBlocked):
            run_gate(records(), obs, queue)
        item = queue.list_conflicts()[0]
        queue.review(item["conflict_id"], "investigating", reviewer="analyst", evidence_ref="case:1", rationale="checking official result", occurred_at_utc=T0 + timedelta(minutes=6))
        queue.review(item["conflict_id"], "resolved", reviewer="reviewer", evidence_ref="official-result:1", rationale="adjudicated source discrepancy", occurred_at_utc=T0 + timedelta(minutes=7))
        with pytest.raises(ResultPublicationBlocked, match="current source observations still disagree"):
            run_gate(records(), obs, queue)


def test_missing_result_observation_blocks_publication(tmp_path):
    with MatchObservationStore(tmp_path / "obs.sqlite") as store, ConflictReviewQueue(tmp_path / "review.sqlite") as queue:
        obs = observations(store)
        with pytest.raises(ResultPublicationBlocked, match="missing source-attributed result observation"):
            run_gate(records(), obs[:1], queue)


def test_conflict_from_another_canonical_match_does_not_block(tmp_path):
    with MatchObservationStore(tmp_path / "obs.sqlite") as store, ConflictReviewQueue(tmp_path / "review.sqlite") as queue:
        other_a = store.append(source_id="provider-a", entity_type="fixture", external_match_id="other-a", observed_at_utc=T0, idempotency_key="oa", payload={"status":"scheduled"})
        other_b = store.append(source_id="provider-b", entity_type="fixture", external_match_id="other-b", observed_at_utc=T0, idempotency_key="ob", payload={"status":"finished"})
        queue.record(
            __import__("omegaplus_engine.data.observation_reconciliation", fromlist=["ObservationConflict"]).ObservationConflict(
                "canonical-other", "fixture", "status",
                (__import__("omegaplus_engine.data.observation_reconciliation", fromlist=["ConflictValue"]).ConflictValue("provider-a","other-a",other_a.observation_id,"scheduled"),
                 __import__("omegaplus_engine.data.observation_reconciliation", fromlist=["ConflictValue"]).ConflictValue("provider-b","other-b",other_b.observation_id,"finished")),
            ), detected_at_utc=T0,
        )
        obs = observations(store)
        assert run_gate(records(), obs, queue).match_record.match_id == "canonical-1"


def test_naive_check_timestamp_rejected(tmp_path):
    with MatchObservationStore(tmp_path / "obs.sqlite") as store, ConflictReviewQueue(tmp_path / "review.sqlite") as queue:
        with pytest.raises(ValueError, match="timezone-aware"):
            verify_result_for_publication(records(), canonical_match_id="canonical-1", approved_canonical_ids=mappings(), observations=observations(store), trust_policy=ResultSourceTrustPolicy(frozenset({"provider-a","provider-b"})), conflict_queue=queue, checked_at_utc=datetime(2026,12,16))



def test_unrelated_result_observations_in_batch_do_not_block_target(tmp_path):
    with MatchObservationStore(tmp_path / "obs.sqlite") as store, ConflictReviewQueue(tmp_path / "review.sqlite") as queue:
        target = observations(store)
        store.append(
            source_id="provider-a", entity_type="result", external_match_id="other-match",
            observed_at_utc=T0, idempotency_key="other-result",
            payload={"status": "finished", "home_goals": 0, "away_goals": 0},
        )
        # The batch includes another fixture not crosswalked to this target.
        # It must not poison publication of canonical-1.
        all_rows = (*target, store.latest("provider-a", "result", "other-match"))
        result = run_gate(records(), all_rows, queue)
        assert result.match_record.match_id == "canonical-1"


def test_selected_result_without_approved_observation_identity_still_blocks(tmp_path):
    with MatchObservationStore(tmp_path / "obs.sqlite") as store, ConflictReviewQueue(tmp_path / "review.sqlite") as queue:
        obs = observations(store)
        # The selected record's provider ID has no approved mapping.
        with pytest.raises(ResultPublicationBlocked, match="missing source-attributed result observation"):
            run_gate(records(), obs, queue, ids={("provider-a", "provider-a-match"): "canonical-1"})
