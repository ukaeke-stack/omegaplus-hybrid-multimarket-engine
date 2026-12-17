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
            "provider-a": "publisher-a",
            "provider-b": "publisher-b",
            "provider-c": "publisher-c",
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


def test_trust_policy_requires_explicit_publisher_independence_mapping():
    with pytest.raises(ValueError, match="source_independence_groups is required"):
        ResultSourceTrustPolicy(frozenset({"provider-a", "provider-b"}))



def test_reconcile_rejects_two_feed_ids_from_the_same_publisher_group():
    grouped_policy = ResultSourceTrustPolicy(
        frozenset({"provider-a-feed-1", "provider-a-feed-2", "provider-b"}),
        source_independence_groups={
            "provider-a-feed-1": "publisher-a",
            "provider-a-feed-2": "publisher-a",
            "provider-b": "publisher-b",
        },
    )
    with pytest.raises(ValueError, match="publisher groups"):
        reconcile_result_sources(
            [result("provider-a-feed-1"), result("provider-a-feed-2")],
            grouped_policy,
        )


def test_reconcile_accepts_distinct_publisher_groups_and_fingerprints_them():
    grouped_policy = ResultSourceTrustPolicy(
        frozenset({"provider-a-feed-1", "provider-a-feed-2", "provider-b"}),
        source_independence_groups={
            "provider-a-feed-1": "publisher-a",
            "provider-a-feed-2": "publisher-a",
            "provider-b": "publisher-b",
        },
    )
    consensus = reconcile_result_sources(
        [result("provider-a-feed-1"), result("provider-b")],
        grouped_policy,
    )
    assert consensus.source_ids == ("provider-a-feed-1", "provider-b")
    assert consensus.consensus_fingerprint.startswith("sha256:")


def test_trust_policy_requires_complete_and_sufficient_independence_groups():
    with pytest.raises(ValueError, match="map every trusted source"):
        ResultSourceTrustPolicy(
            frozenset({"provider-a", "provider-b"}),
            source_independence_groups={"provider-a": "publisher-a"},
        )
    with pytest.raises(ValueError, match="too few distinct groups"):
        ResultSourceTrustPolicy(
            frozenset({"provider-a", "provider-b"}),
            source_independence_groups={
                "provider-a": "same-publisher",
                "provider-b": "same-publisher",
            },
        )


def test_consensus_fingerprint_changes_when_publisher_group_mapping_changes():
    first_policy = ResultSourceTrustPolicy(
        frozenset({"provider-a", "provider-b"}),
        source_independence_groups={
            "provider-a": "publisher-a",
            "provider-b": "publisher-b",
        },
    )
    second_policy = ResultSourceTrustPolicy(
        frozenset({"provider-a", "provider-b"}),
        source_independence_groups={
            "provider-a": "publisher-a",
            "provider-b": "publisher-c",
        },
    )
    records = [result("provider-a"), result("provider-b")]
    first = reconcile_result_sources(records, first_policy)
    second = reconcile_result_sources(records, second_policy)
    assert first.consensus_fingerprint != second.consensus_fingerprint



def test_policy_normalizes_source_and_publisher_group_identifiers():
    configured = ResultSourceTrustPolicy(
        frozenset({" provider-a ", "provider-b"}),
        source_independence_groups={
            " provider-a ": " publisher-a ",
            "provider-b": "publisher-b",
        },
    )
    assert configured.trusted_source_ids == frozenset({"provider-a", "provider-b"})
    assert configured.independence_group_for("provider-a") == "publisher-a"
    consensus = reconcile_result_sources(
        [result(" provider-a "), result("provider-b")], configured
    )
    assert consensus.source_ids == ("provider-a", "provider-b")


def test_policy_rejects_source_and_group_key_collisions_after_normalization():
    with pytest.raises(ValueError, match="unique after whitespace normalization"):
        ResultSourceTrustPolicy(
            frozenset({"provider-a", " provider-a "}),
            source_independence_groups={
                "provider-a": "publisher-a",
                " provider-a ": "publisher-b",
            },
        )
    with pytest.raises(ValueError, match="duplicate source IDs after normalization"):
        ResultSourceTrustPolicy(
            frozenset({"provider-a", "provider-b"}),
            source_independence_groups={
                "provider-a": "publisher-a",
                " provider-a ": "publisher-b",
                "provider-b": "publisher-c",
            },
        )
