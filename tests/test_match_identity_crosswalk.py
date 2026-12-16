from datetime import datetime, timedelta, timezone
import sqlite3

import pytest

from omegaplus_engine.data.match_identity import MatchIdentityCrosswalk


NOW = datetime(2026, 12, 16, 10, 0, tzinfo=timezone.utc)


def propose(store, **overrides):
    values = dict(
        left_source_id="provider-a",
        left_external_match_id="fixture-17",
        right_source_id="provider-b",
        right_external_match_id="match-991",
        rationale="Same teams, competition and scheduled kickoff; operator review required.",
        evidence_reference="review://fixture-candidate/17",
        proposed_at_utc=NOW,
        idempotency_key="candidate:a17:b991:v1",
    )
    values.update(overrides)
    return store.propose_link(**values)


def test_proposal_is_pending_and_does_not_create_canonical_mapping(tmp_path):
    with MatchIdentityCrosswalk(tmp_path / "crosswalk.sqlite") as store:
        candidate = propose(store)
        assert candidate.candidate_id > 0
        assert store.canonical_id("provider-a", "fixture-17") is None
        assert store.canonical_id("provider-b", "match-991") is None
        assert store.decisions(candidate.candidate_id) == ()


def test_explicit_approval_maps_both_source_ids_to_same_canonical_id(tmp_path):
    with MatchIdentityCrosswalk(tmp_path / "crosswalk.sqlite") as store:
        candidate = propose(store)
        decision = store.decide(
            candidate.candidate_id, status="approved", canonical_match_id="match-canonical-42",
            reviewer="operator-1", evidence_reference="review://approval/42",
            decided_at_utc=NOW + timedelta(minutes=1),
        )
        assert decision.status == "approved"
        assert store.canonical_id("provider-a", "fixture-17") == "match-canonical-42"
        assert store.canonical_id("provider-b", "match-991") == "match-canonical-42"


def test_reversed_proposal_is_idempotent_and_same_pair_order_is_canonical(tmp_path):
    with MatchIdentityCrosswalk(tmp_path / "crosswalk.sqlite") as store:
        first = propose(store)
        second = propose(
            store,
            left_source_id="provider-b", left_external_match_id="match-991",
            right_source_id="provider-a", right_external_match_id="fixture-17",
        )
        assert first.candidate_id == second.candidate_id


def test_idempotency_key_reuse_with_different_candidate_is_rejected(tmp_path):
    with MatchIdentityCrosswalk(tmp_path / "crosswalk.sqlite") as store:
        propose(store)
        with pytest.raises(ValueError, match="different candidate"):
            propose(store, right_external_match_id="other-match")


def test_same_source_identity_cannot_be_linked_to_itself(tmp_path):
    with MatchIdentityCrosswalk(tmp_path / "crosswalk.sqlite") as store:
        with pytest.raises(ValueError, match="cannot be linked to itself"):
            propose(store, right_source_id="provider-a", right_external_match_id="fixture-17")


def test_approval_requires_explicit_reviewer_and_evidence(tmp_path):
    with MatchIdentityCrosswalk(tmp_path / "crosswalk.sqlite") as store:
        candidate = propose(store)
        with pytest.raises(ValueError, match="reviewer"):
            store.decide(
                candidate.candidate_id, status="approved", canonical_match_id="canonical-1",
                reviewer=" ", evidence_reference="review://approval",
                decided_at_utc=NOW,
            )
        with pytest.raises(ValueError, match="canonical_match_id"):
            store.decide(
                candidate.candidate_id, status="approved", reviewer="operator",
                evidence_reference="review://approval", decided_at_utc=NOW,
            )


def test_conflicting_approved_mapping_is_rejected(tmp_path):
    with MatchIdentityCrosswalk(tmp_path / "crosswalk.sqlite") as store:
        first = propose(store)
        store.decide(
            first.candidate_id, status="approved", canonical_match_id="canonical-1",
            reviewer="operator", evidence_reference="review://approval/1",
            decided_at_utc=NOW,
        )
        second = propose(
            store, right_source_id="provider-c", right_external_match_id="match-992",
            idempotency_key="candidate:a17:c992:v1",
        )
        with pytest.raises(ValueError, match="different canonical match ID"):
            store.decide(
                second.candidate_id, status="approved", canonical_match_id="canonical-2",
                reviewer="operator", evidence_reference="review://approval/2",
                decided_at_utc=NOW + timedelta(minutes=1),
            )


def test_rejection_does_not_create_mapping_and_decisions_are_append_only(tmp_path):
    path = tmp_path / "crosswalk.sqlite"
    with MatchIdentityCrosswalk(path) as store:
        candidate = propose(store)
        decision = store.decide(
            candidate.candidate_id, status="rejected", reviewer="operator",
            evidence_reference="review://rejection/1", decided_at_utc=NOW,
        )
        assert decision.status == "rejected"
        assert store.canonical_id("provider-a", "fixture-17") is None
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            store._db.execute(
                "UPDATE identity_decisions SET status = 'approved' WHERE decision_id = ?",
                (decision.decision_id,),
            )
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            store._db.execute(
                "DELETE FROM identity_candidates WHERE candidate_id = ?",
                (candidate.candidate_id,),
            )


def test_timestamps_must_be_timezone_aware(tmp_path):
    with MatchIdentityCrosswalk(tmp_path / "crosswalk.sqlite") as store:
        with pytest.raises(ValueError, match="timezone-aware"):
            propose(store, proposed_at_utc=datetime(2026, 12, 16, 10, 0))


def test_rejected_then_reapproved_history_is_retained(tmp_path):
    with MatchIdentityCrosswalk(tmp_path / "crosswalk.sqlite") as store:
        candidate = propose(store)
        store.decide(
            candidate.candidate_id, status="rejected", reviewer="operator-1",
            evidence_reference="review://rejection", decided_at_utc=NOW,
        )
        store.decide(
            candidate.candidate_id, status="approved", canonical_match_id="canonical-42",
            reviewer="operator-2", evidence_reference="review://later-approval",
            decided_at_utc=NOW + timedelta(hours=1),
        )
        assert [item.status for item in store.decisions(candidate.candidate_id)] == [
            "rejected", "approved"
        ]
        assert store.canonical_id("provider-a", "fixture-17") == "canonical-42"


def test_later_rejection_revokes_active_mapping_without_erasing_approval_history(tmp_path):
    with MatchIdentityCrosswalk(tmp_path / "crosswalk.sqlite") as store:
        candidate = propose(store)
        store.decide(
            candidate.candidate_id, status="approved", canonical_match_id="canonical-42",
            reviewer="operator-1", evidence_reference="review://approval/42",
            decided_at_utc=NOW,
        )
        assert store.canonical_id("provider-a", "fixture-17") == "canonical-42"
        store.decide(
            candidate.candidate_id, status="rejected", reviewer="operator-2",
            evidence_reference="review://revocation/42",
            decided_at_utc=NOW + timedelta(minutes=5),
        )
        assert store.canonical_id("provider-a", "fixture-17") is None
        assert [item.status for item in store.decisions(candidate.candidate_id)] == [
            "approved", "rejected"
        ]
