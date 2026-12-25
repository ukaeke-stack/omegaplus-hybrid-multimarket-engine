from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.results_verification import ResultSourceTrustPolicy
from omegaplus_engine.data.result_revision_consensus_ledger import ResultRevisionConsensusLedger

UTC = timezone.utc
KICKOFF = datetime(2026, 12, 20, 15, 0, tzinfo=UTC)


def record(source, home=2, away=1, retrieved=KICKOFF + timedelta(hours=3),
           home_team="Home FC", away_team="Away FC", competition="Premier Division"):
    return MatchRecord(
        match_id="canonical-fixture-1", kickoff_utc=KICKOFF,
        competition=competition, home_team=home_team, away_team=away_team,
        home_goals=home, away_goals=away, source=source,
        retrieved_at_utc=retrieved,
    )


def policy(groups=None):
    return ResultSourceTrustPolicy(
        frozenset({"source-a", "source-b", "source-c"}),
        source_independence_groups=groups,
    )


def test_two_independent_agreeing_sources_create_consensus(tmp_path):
    ledger = ResultRevisionConsensusLedger(tmp_path / "results.sqlite")
    ledger.append(record("source-a"), policy())
    ledger.append(record("source-b", retrieved=KICKOFF + timedelta(hours=4)), policy())
    decision = ledger.evaluate("canonical-fixture-1", policy())
    assert decision.status == "consensus"
    assert decision.reason_code == "independent_sources_agree"
    assert decision.score == (2, 1)
    assert decision.latest_source_ids == ("source-a", "source-b")
    assert decision.research_eligible is False
    assert decision.consensus_fingerprint.startswith("sha256:")


def test_score_conflict_blocks_consensus_and_preserves_both_observations(tmp_path):
    ledger = ResultRevisionConsensusLedger(tmp_path / "results.sqlite")
    ledger.append(record("source-a", home=2), policy())
    ledger.append(record("source-b", home=1), policy())
    decision = ledger.evaluate("canonical-fixture-1", policy())
    assert (decision.status, decision.reason_code) == ("conflict", "score_conflict")
    assert len(ledger.history("canonical-fixture-1")) == 2


def test_corrected_source_result_is_appended_and_can_resolve_conflict(tmp_path):
    ledger = ResultRevisionConsensusLedger(tmp_path / "results.sqlite")
    ledger.append(record("source-a", home=2), policy())
    ledger.append(record("source-b", home=1), policy())
    conflict = ledger.evaluate("canonical-fixture-1", policy())
    correction = ledger.append(
        record("source-b", home=2, retrieved=KICKOFF + timedelta(hours=5)), policy()
    )
    resolved = ledger.evaluate("canonical-fixture-1", policy())
    assert conflict.status == "conflict"
    assert correction.source_revision == 2
    assert not correction.duplicate
    assert resolved.status == "consensus"
    assert resolved.score == (2, 1)
    assert len(ledger.history("canonical-fixture-1")) == 3


def test_exact_duplicate_observation_is_idempotent(tmp_path):
    ledger = ResultRevisionConsensusLedger(tmp_path / "results.sqlite")
    first = ledger.append(record("source-a"), policy())
    duplicate = ledger.append(record("source-a"), policy())
    assert first.observation_fingerprint == duplicate.observation_fingerprint
    assert duplicate.duplicate
    assert duplicate.source_revision == 1
    assert len(ledger.history("canonical-fixture-1")) == 1


def test_same_independence_group_does_not_count_as_two_sources(tmp_path):
    grouped = policy({"source-a": "shared", "source-b": "shared", "source-c": "independent"})
    ledger = ResultRevisionConsensusLedger(tmp_path / "results.sqlite")
    ledger.append(record("source-a"), grouped)
    ledger.append(record("source-b"), grouped)
    decision = ledger.evaluate("canonical-fixture-1", grouped)
    assert decision.status == "pending"
    assert decision.reason_code == "insufficient_independent_sources"


def test_fixture_identity_conflict_blocks_score_consensus(tmp_path):
    ledger = ResultRevisionConsensusLedger(tmp_path / "results.sqlite")
    ledger.append(record("source-a"), policy())
    ledger.append(record("source-b", home_team="Different Home FC"), policy())
    decision = ledger.evaluate("canonical-fixture-1", policy())
    assert decision.status == "conflict"
    assert decision.reason_code == "fixture_identity_conflict"


def test_untrusted_sources_and_invalid_times_fail_closed(tmp_path):
    ledger = ResultRevisionConsensusLedger(tmp_path / "results.sqlite")
    with pytest.raises(ValueError, match="untrusted"):
        ledger.append(record("unknown"), policy())
    invalid = record("source-a", retrieved=KICKOFF - timedelta(seconds=1))
    with pytest.raises(ValueError, match="cannot precede kickoff"):
        ledger.append(invalid, policy())


def test_history_is_append_only(tmp_path):
    ledger = ResultRevisionConsensusLedger(tmp_path / "results.sqlite")
    ledger.append(record("source-a"), policy())
    with ledger._connect() as db:
        with pytest.raises(Exception, match="append-only"):
            db.execute("UPDATE result_observations SET home_goals=9")


def test_new_policy_version_does_not_mix_old_observations(tmp_path):
    ledger = ResultRevisionConsensusLedger(tmp_path / "results.sqlite")
    old = policy()
    new = ResultSourceTrustPolicy(
        old.trusted_source_ids, policy_version="result-source-trust-v2"
    )
    ledger.append(record("source-a"), old)
    assert ledger.evaluate("canonical-fixture-1", new).reason_code == "no_observations"
