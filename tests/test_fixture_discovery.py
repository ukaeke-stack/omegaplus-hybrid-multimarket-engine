from datetime import datetime, timezone

import pytest

from omegaplus_engine.data.fixture_candidate_registry import FixtureCandidateRegistry
from omegaplus_engine.data.fixture_discovery import propose_fixture_observations
from omegaplus_engine.data.api_football_result_poller import PROVIDER_ID
from omegaplus_engine.data.fixture_binding_registry import FixtureBindingRegistry


NOW = datetime(2026, 12, 21, 8, tzinfo=timezone.utc)


def observation(status="NS", fixture_id="api-football:123"):
    return {
        "fixture_id": fixture_id,
        "kickoff_utc": "2026-12-21T18:30:00+00:00",
        "competition": "League",
        "home_team": "Home",
        "away_team": "Away",
        "status": status,
        "source": "api-football",
        "retrieved_at_utc": "2026-12-21T08:00:00+00:00",
        "fingerprint": "sha256:fixture-evidence-123",
    }


def test_discovery_creates_pending_proposal_not_approved_binding(tmp_path):
    candidates = FixtureCandidateRegistry(tmp_path / "candidates.sqlite")
    result = propose_fixture_observations([observation()], candidates)
    pending = candidates.pending(provider_id=PROVIDER_ID)
    assert result == {"proposals_submitted": 1, "observations_skipped": 0}
    assert len(pending) == 1
    assert pending[0].provider_fixture_id == "123"
    assert pending[0].proposal_id
    assert pending[0].provider_status == "NS"


def test_non_scheduled_and_other_provider_observations_are_skipped(tmp_path):
    candidates = FixtureCandidateRegistry(tmp_path / "candidates.sqlite")
    result = propose_fixture_observations(
        [observation("1H"), observation("NS", "other-provider:1")],
        candidates,
    )
    assert result == {"proposals_submitted": 0, "observations_skipped": 2}
    assert candidates.pending(provider_id=PROVIDER_ID) == ()


def test_duplicate_evidence_is_idempotent(tmp_path):
    candidates = FixtureCandidateRegistry(tmp_path / "candidates.sqlite")
    propose_fixture_observations([observation(), observation()], candidates)
    assert len(candidates.pending(provider_id=PROVIDER_ID)) == 1


def test_review_dismissal_removes_proposal_from_pending_queue(tmp_path):
    candidates = FixtureCandidateRegistry(tmp_path / "candidates.sqlite")
    propose_fixture_observations([observation()], candidates)
    item = candidates.pending(provider_id=PROVIDER_ID)[0]
    candidates.review(
        proposal_id=item.proposal_id,
        decision="dismissed",
        reviewer="reviewer",
        rationale="Fixture identity conflict",
        reviewed_at=NOW,
    )
    assert candidates.pending(provider_id=PROVIDER_ID) == ()


def test_naive_review_timestamp_rejected(tmp_path):
    candidates = FixtureCandidateRegistry(tmp_path / "candidates.sqlite")
    propose_fixture_observations([observation()], candidates)
    item = candidates.pending(provider_id=PROVIDER_ID)[0]
    with pytest.raises(ValueError, match="timezone-aware"):
        candidates.review(
            proposal_id=item.proposal_id,
            decision="dismissed",
            reviewer="reviewer",
            rationale="Not enough evidence",
            reviewed_at=datetime(2026, 12, 21, 8),
        )



def test_candidate_proposal_never_authorizes_result_polling(tmp_path):
    candidates = FixtureCandidateRegistry(tmp_path / "candidates.sqlite")
    bindings = FixtureBindingRegistry(tmp_path / "bindings.sqlite")
    propose_fixture_observations([observation()], candidates)
    assert candidates.pending(provider_id=PROVIDER_ID)
    assert bindings.approved_binding(
        provider_id=PROVIDER_ID,
        provider_fixture_id="123",
    ) is None


def test_candidate_proposal_and_review_records_are_append_only(tmp_path):
    candidates = FixtureCandidateRegistry(tmp_path / "candidates.sqlite")
    propose_fixture_observations([observation()], candidates)
    item = candidates.pending(provider_id=PROVIDER_ID)[0]
    with candidates._connect() as db:
        with pytest.raises(Exception, match="append-only"):
            db.execute(
                "UPDATE fixture_candidate_proposals SET home_team='Changed' WHERE proposal_id=?",
                (item.proposal_id,),
            )
        with pytest.raises(Exception, match="append-only"):
            db.execute(
                "DELETE FROM fixture_candidate_proposals WHERE proposal_id=?",
                (item.proposal_id,),
            )
    candidates.review(
        proposal_id=item.proposal_id,
        decision="dismissed",
        reviewer="reviewer",
        rationale="Duplicate fixture identity",
        reviewed_at=NOW,
    )
    with candidates._connect() as db:
        with pytest.raises(Exception, match="append-only"):
            db.execute(
                "DELETE FROM fixture_candidate_reviews WHERE proposal_id=?",
                (item.proposal_id,),
            )


def test_verified_candidate_still_requires_separate_canonical_binding(tmp_path):
    candidates = FixtureCandidateRegistry(tmp_path / "candidates.sqlite")
    bindings = FixtureBindingRegistry(tmp_path / "bindings.sqlite")
    propose_fixture_observations([observation()], candidates)
    item = candidates.pending(provider_id=PROVIDER_ID)[0]
    candidates.review(
        proposal_id=item.proposal_id,
        decision="verified",
        reviewer="reviewer",
        rationale="Provider fixture metadata independently checked",
        reviewed_at=NOW,
    )
    assert candidates.pending(provider_id=PROVIDER_ID) == ()
    assert bindings.approved_binding(
        provider_id=PROVIDER_ID,
        provider_fixture_id="123",
    ) is None
