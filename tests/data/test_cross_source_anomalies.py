from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.reconciliation import (
    FixturePair, ReconciliationResult,
)
from omegaplus_engine.data.cross_source_anomalies import detect_cross_source_anomalies


UTC = timezone.utc
BASE = datetime(2026, 12, 18, 12, tzinfo=UTC)


def record(match_id, source, *, kickoff=BASE, retrieved=BASE + timedelta(hours=3),
           home_goals=2, away_goals=1):
    return MatchRecord(
        match_id=match_id, kickoff_utc=kickoff, competition="League",
        home_team="Home FC", away_team="Away FC", home_goals=home_goals,
        away_goals=away_goals, source=source, retrieved_at_utc=retrieved,
    )


def result(left, right, **kwargs):
    pair = FixturePair(
        left=left, right=right,
        kickoff_delta_seconds=abs((left.kickoff_utc-right.kickoff_utc).total_seconds()),
        score_conflict=(left.home_goals, left.away_goals) != (right.home_goals, right.away_goals),
    )
    return ReconciliationResult(
        matched=(pair,), ambiguous_left_ids=(), ambiguous_right_ids=(),
        unmatched_left_ids=(), unmatched_right_ids=(), score_conflict_pairs=(pair,) if pair.score_conflict else (),
    )


def test_detects_score_kickoff_and_retrieval_disagreements():
    left = record("left-1", "provider-a")
    right = record(
        "right-1", "provider-b", kickoff=BASE + timedelta(minutes=9),
        retrieved=BASE + timedelta(hours=6), home_goals=0, away_goals=0,
    )
    report = detect_cross_source_anomalies(result(left, right))
    kinds = {item["kind"] for item in report["anomalies"]}
    assert kinds == {
        "score_disagreement", "kickoff_time_divergence", "retrieval_time_divergence",
    }
    assert report["high_severity_count"] == 1
    assert report["warning_count"] == 2
    assert report["provider_selection_performed"] is False
    assert report["record_mutation_performed"] is False


def test_same_provider_pair_is_flagged():
    report = detect_cross_source_anomalies(result(record("a", "same"), record("b", "SAME")))
    assert report["anomalies"][0]["kind"] == "same_provider_comparison"


def test_threshold_boundaries_are_not_flagged():
    left = record("a", "one")
    right = record("b", "two", kickoff=BASE + timedelta(minutes=5),
                   retrieved=BASE + timedelta(hours=4))
    report = detect_cross_source_anomalies(result(left, right))
    assert report["anomaly_count"] == 0


def test_anomaly_fingerprint_is_deterministic_and_input_type_is_checked():
    left = record("a", "one", home_goals=1, away_goals=0)
    right = record("b", "two", home_goals=0, away_goals=0)
    reconciled = result(left, right)
    assert detect_cross_source_anomalies(reconciled)["fingerprint"] == detect_cross_source_anomalies(reconciled)["fingerprint"]
    with pytest.raises(TypeError, match="ReconciliationResult"):
        detect_cross_source_anomalies(object())


def test_negative_threshold_is_rejected():
    with pytest.raises(ValueError, match="non-negative"):
        detect_cross_source_anomalies(
            result(record("a", "one"), record("b", "two")),
            kickoff_warning_threshold=timedelta(seconds=-1),
        )


def test_ambiguous_and_unmatched_ids_are_preserved():
    reconciled = ReconciliationResult(
        matched=(), ambiguous_left_ids=("amb-l",), ambiguous_right_ids=("amb-r",),
        unmatched_left_ids=("unmatched-l",), unmatched_right_ids=("unmatched-r",),
        score_conflict_pairs=(),
    )
    report = detect_cross_source_anomalies(reconciled)
    assert report["ambiguous_left_ids"] == ["amb-l"]
    assert report["ambiguous_right_ids"] == ["amb-r"]
    assert report["unmatched_left_ids"] == ["unmatched-l"]
    assert report["unmatched_right_ids"] == ["unmatched-r"]
