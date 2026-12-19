"""Adversarial and determinism checks for verified result reconciliation."""
from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.results_verification import (
    ResultSourceTrustPolicy,
    reconcile_result_sources,
)

UTC = timezone.utc
KICKOFF = datetime(2026, 12, 1, 15, 0, tzinfo=UTC)


def record(source: str, *, retrieved_at: datetime | None = None, **overrides) -> MatchRecord:
    values = {
        "match_id": "fixture-42",
        "kickoff_utc": KICKOFF,
        "competition": "Premier Division",
        "home_team": "Home FC",
        "away_team": "Away FC",
        "home_goals": 2,
        "away_goals": 1,
        "source": source,
        "retrieved_at_utc": retrieved_at or KICKOFF + timedelta(hours=3),
    }
    values.update(overrides)
    return MatchRecord(**values)


def policy(version: str = "trust-v1") -> ResultSourceTrustPolicy:
    return ResultSourceTrustPolicy(
        frozenset({"provider-a", "provider-b", "provider-c"}),
        policy_version=version,
    )


def test_consensus_fingerprint_is_independent_of_input_source_order():
    rows = [
        record("provider-a", retrieved_at=KICKOFF + timedelta(hours=3)),
        record("provider-b", retrieved_at=KICKOFF + timedelta(hours=4)),
    ]
    forward = reconcile_result_sources(rows, policy())
    reverse = reconcile_result_sources(list(reversed(rows)), policy())

    assert forward.consensus_fingerprint == reverse.consensus_fingerprint
    assert forward.match_record == reverse.match_record
    assert forward.source_ids == ("provider-a", "provider-b")


def test_consensus_fingerprint_changes_when_trust_policy_version_changes():
    rows = [record("provider-a"), record("provider-b")]

    first = reconcile_result_sources(rows, policy("trust-v1"))
    second = reconcile_result_sources(rows, policy("trust-v2"))

    assert first.consensus_fingerprint != second.consensus_fingerprint
    assert first.policy_version == "trust-v1"
    assert second.policy_version == "trust-v2"


def test_consensus_normalizes_equivalent_timezone_offsets_before_comparison():
    kickoff_plus_two = KICKOFF.astimezone(timezone(timedelta(hours=2)))
    rows = [
        record("provider-a"),
        record(
            "provider-b",
            kickoff_utc=kickoff_plus_two,
            retrieved_at=kickoff_plus_two + timedelta(hours=3),
        ),
    ]

    consensus = reconcile_result_sources(rows, policy())

    assert consensus.match_record.kickoff_utc == KICKOFF
    assert consensus.match_record.over_2_5 is True


@pytest.mark.parametrize(
    "field,value",
    [
        ("match_id", " "),
        ("competition", ""),
        ("home_team", " "),
        ("away_team", ""),
    ],
)
def test_consensus_rejects_blank_fixture_identity_fields(field, value):
    rows = [record("provider-a", **{field: value}), record("provider-b", **{field: value})]

    with pytest.raises(ValueError, match=field):
        reconcile_result_sources(rows, policy())


@pytest.mark.parametrize("score", [True, 2.5, -1])
def test_consensus_rejects_boolean_fractional_and_negative_goal_values(score):
    rows = [
        record("provider-a", home_goals=score),
        record("provider-b", home_goals=score),
    ]

    with pytest.raises(ValueError, match="non-negative integer"):
        reconcile_result_sources(rows, policy())
