from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.results_verification import (
    ResultSourceTrustPolicy,
    reconcile_result_sources,
)

UTC = timezone.utc
KICKOFF = datetime(2026, 12, 1, 15, 0, tzinfo=UTC)


def result(source, *, home_goals=2, away_goals=1, match_id="fixture-1",
           home="Home FC", away="Away FC", kickoff=KICKOFF, retrieved=None):
    return MatchRecord(
        match_id=match_id, kickoff_utc=kickoff, competition="Premier Division",
        home_team=home, away_team=away, home_goals=home_goals, away_goals=away_goals,
        source=source, retrieved_at_utc=retrieved or kickoff + timedelta(hours=3),
    )


def policy():
    return ResultSourceTrustPolicy(
        frozenset({"provider-a", "provider-b", "provider-c"}),
        source_independence_groups={
            "provider-a": "operator-a", "provider-b": "operator-b", "provider-c": "operator-c",
        },
    )


def test_reconcile_requires_two_trusted_independent_sources_and_emits_fingerprint():
    consensus = reconcile_result_sources(
        [result("provider-a"), result("provider-b", retrieved=KICKOFF + timedelta(hours=4))],
        policy(),
    )
    assert consensus.source_ids == ("provider-a", "provider-b")
    assert consensus.match_record.over_2_5 is True
    assert consensus.match_record.source == f"consensus:{consensus.consensus_fingerprint}"
    assert consensus.match_record.retrieved_at_utc == KICKOFF + timedelta(hours=4)
    assert consensus.consensus_fingerprint.startswith("sha256:")


def test_reconcile_rejects_single_source_unknown_source_and_duplicate_source():
    with pytest.raises(ValueError, match="at least 2 independent"):
        reconcile_result_sources([result("provider-a")], policy())
    with pytest.raises(ValueError, match="untrusted result source"):
        reconcile_result_sources([result("provider-a"), result("unknown")], policy())
    with pytest.raises(ValueError, match="duplicate independent"):
        reconcile_result_sources([result("provider-a"), result("provider-a")], policy())


def test_reconcile_rejects_score_or_fixture_disagreement():
    with pytest.raises(ValueError, match="full-time score"):
        reconcile_result_sources(
            [result("provider-a"), result("provider-b", home_goals=1, away_goals=1)],
            policy(),
        )
    with pytest.raises(ValueError, match="fixture identity"):
        reconcile_result_sources(
            [result("provider-a"), result("provider-b", home="Other FC")],
            policy(),
        )


def test_reconcile_rejects_pre_kickoff_retrieval_and_malformed_scores():
    with pytest.raises(ValueError, match="retrieved before fixture kickoff"):
        reconcile_result_sources(
            [result("provider-a", retrieved=KICKOFF - timedelta(minutes=1)), result("provider-b")],
            policy(),
        )
    with pytest.raises(ValueError, match="non-negative integer"):
        reconcile_result_sources(
            [result("provider-a", home_goals=-1), result("provider-b", home_goals=-1)],
            policy(),
        )


def test_trust_policy_requires_at_least_two_sources():
    with pytest.raises(ValueError, match="at least 2"):
        ResultSourceTrustPolicy(frozenset({"provider-a"}), minimum_independent_sources=1)



def test_reconcile_rejects_sources_sharing_the_same_operator_group():
    shared_group_policy = ResultSourceTrustPolicy(
        frozenset({"provider-a", "provider-b"}),
        minimum_independent_sources=2,
        source_independence_groups={"provider-a": "same-owner", "provider-b": "same-owner"},
    )
    with pytest.raises(ValueError, match="independently operated"):
        reconcile_result_sources(
            [result("provider-a"), result("provider-b")],
            shared_group_policy,
        )


def test_trust_policy_requires_explicit_independence_mapping():
    with pytest.raises(ValueError, match="source_independence_groups"):
        ResultSourceTrustPolicy(frozenset({"provider-a", "provider-b"}))
