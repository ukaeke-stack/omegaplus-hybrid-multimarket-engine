from datetime import datetime, timezone
import sqlite3

import pytest

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.results_verification import (
    ResultSourceTrustPolicy,
    reconcile_result_sources,
)
from omegaplus_engine.reporting import PredictionPerformanceLedger

UTC = timezone.utc


def dt(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def publish(ledger):
    return ledger.publish_report(
        report_id="over25-2026-12-16",
        report_date_wat="2026-12-16",
        report_type="OMEGAPLUS OVER 2.5 GOALS",
        published_at_utc=dt("2026-12-16T08:00:00Z"),
        source_manifest={"fixture_source": "verified-feed:sample"},
        selections=[
            {
                "selection_id": "sel-1", "match_id": "match-1",
                "competition": "League One", "home_team": "Home A", "away_team": "Away A",
                "kickoff_utc": dt("2026-12-16T15:00:00Z"),
                "market": "over_2_5", "selection": "Over 2.5",
                "confidence_pct": 72.5, "source_refs": ["fixture-source:1"],
            },
            {
                "selection_id": "sel-2", "match_id": "match-2",
                "competition": "League Two", "home_team": "Home B", "away_team": "Away B",
                "kickoff_utc": dt("2026-12-16T17:00:00Z"),
                "market": "over_2_5", "selection": "Over 2.5",
                "confidence_pct": 68.0, "source_refs": ["fixture-source:2"],
            },
        ],
    )


def settle(ledger, selection_id, status, score):
    return ledger.append_settlement(
        selection_id, status=status, source_provenance="verified-results:sample",
        settled_at_utc=dt("2026-12-16T20:00:00Z"),
        retrieved_at_utc=dt("2026-12-16T20:05:00Z"),
        home_goals=score[0] if score else None,
        away_goals=score[1] if score else None,
    )


def test_published_selections_are_immutable_and_retries_are_idempotent(tmp_path):
    ledger = PredictionPerformanceLedger(tmp_path / "performance.sqlite")
    first = publish(ledger)
    repeated = publish(ledger)
    assert first["status"] == "report_published"
    assert repeated["status"] == "existing_report_reused"
    with sqlite3.connect(tmp_path / "performance.sqlite") as connection:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute("UPDATE published_selections SET confidence_pct=99")
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute("DELETE FROM published_reports")


def test_daily_accuracy_excludes_pending_and_reports_void_separately(tmp_path):
    ledger = PredictionPerformanceLedger(tmp_path / "performance.sqlite")
    publish(ledger)
    settle(ledger, "sel-1", "win", (2, 1))
    settle(ledger, "sel-2", "void", None)
    result = ledger.performance(report_date_wat="2026-12-16")
    assert result == {
        "published": 2, "win": 1, "loss": 0, "void": 1,
        "pending": 0, "settled_decisions": 1, "accuracy_pct": 100.0,
    }


def test_cumulative_accuracy_and_pending_count_are_separate(tmp_path):
    ledger = PredictionPerformanceLedger(tmp_path / "performance.sqlite")
    publish(ledger)
    settle(ledger, "sel-1", "win", (2, 1))
    result = ledger.performance(through_date_wat="2026-12-16")
    assert result["published"] == 2
    assert result["win"] == 1
    assert result["pending"] == 1
    assert result["accuracy_pct"] == 100.0


def test_settlement_correction_is_appended_not_overwritten(tmp_path):
    ledger = PredictionPerformanceLedger(tmp_path / "performance.sqlite")
    publish(ledger)
    first = settle(ledger, "sel-1", "win", (2, 1))
    with pytest.raises(ValueError, match="explicitly correct"):
        ledger.append_settlement(
            "sel-1", status="loss", source_provenance="verified-results:corrected",
            settled_at_utc=dt("2026-12-16T20:00:00Z"),
            retrieved_at_utc=dt("2026-12-16T20:10:00Z"),
            home_goals=0, away_goals=1,
        )
    corrected = ledger.append_settlement(
        "sel-1", status="loss", source_provenance="verified-results:corrected",
        settled_at_utc=dt("2026-12-16T20:00:00Z"),
        retrieved_at_utc=dt("2026-12-16T20:10:00Z"),
        home_goals=0, away_goals=1, correction_of_event_id=first["event_id"],
    )
    assert corrected["status"] == "settlement_appended"
    assert ledger.performance(report_date_wat="2026-12-16")["loss"] == 1


def test_invalid_market_confidence_timestamps_and_scores_are_rejected(tmp_path):
    ledger = PredictionPerformanceLedger(tmp_path / "performance.sqlite")
    with pytest.raises(ValueError, match="confidence_pct"):
        ledger.publish_report(
            report_id="bad", report_date_wat="2026-12-16", report_type="test",
            published_at_utc=dt("2026-12-16T08:00:00Z"),
            selections=[{
                "selection_id": "bad-1", "match_id": "m1", "competition": "L",
                "home_team": "A", "away_team": "B", "kickoff_utc": dt("2026-12-16T15:00:00Z"),
                "market": "over_2_5", "selection": "Over 2.5",
                "confidence_pct": 101, "source_refs": [],
            }],
        )
    publish(ledger)
    with pytest.raises(ValueError, match="non-negative integer"):
        ledger.append_settlement(
            "sel-1", status="win", source_provenance="results:test",
            settled_at_utc=dt("2026-12-16T20:00:00Z"),
            retrieved_at_utc=dt("2026-12-16T20:05:00Z"), home_goals=-1, away_goals=2,
        )



def test_over25_result_adapter_derives_win_from_three_or_more_goals(tmp_path):
    ledger = PredictionPerformanceLedger(tmp_path / "performance.sqlite")
    publish(ledger)
    result = ledger.settle_over25_result(
        "sel-1", result_state="final", home_goals=2, away_goals=1,
        source_provenance="official-match-centre:fixture-1",
        settled_at_utc=dt("2026-12-16T20:00:00Z"),
        retrieved_at_utc=dt("2026-12-16T20:05:00Z"),
    )
    assert result["status"] == "settlement_appended"
    stats = ledger.performance(report_date_wat="2026-12-16")
    assert stats["win"] == 1
    assert stats["loss"] == 0


def test_over25_result_adapter_derives_loss_at_two_total_goals(tmp_path):
    ledger = PredictionPerformanceLedger(tmp_path / "performance.sqlite")
    publish(ledger)
    ledger.settle_over25_result(
        "sel-1", result_state="full_time", home_goals=1, away_goals=1,
        source_provenance="official-match-centre:fixture-1",
        settled_at_utc=dt("2026-12-16T20:00:00Z"),
        retrieved_at_utc=dt("2026-12-16T20:05:00Z"),
    )
    assert ledger.performance(report_date_wat="2026-12-16")["loss"] == 1


def test_over25_result_adapter_rejects_non_final_and_unsupported_selection(tmp_path):
    ledger = PredictionPerformanceLedger(tmp_path / "performance.sqlite")
    publish(ledger)
    common = dict(
        home_goals=2, away_goals=1, source_provenance="results:sample",
        settled_at_utc=dt("2026-12-16T20:00:00Z"),
        retrieved_at_utc=dt("2026-12-16T20:05:00Z"),
    )
    with pytest.raises(ValueError, match="final result"):
        ledger.settle_over25_result("sel-1", result_state="live", **common)

    unsupported = PredictionPerformanceLedger(tmp_path / "unsupported.sqlite")
    unsupported.publish_report(
        report_id="unsupported-report", report_date_wat="2026-12-16",
        report_type="unsupported-market",
        published_at_utc=dt("2026-12-16T08:00:00Z"),
        selections=[{
            "selection_id": "winner-1", "match_id": "winner-match",
            "competition": "League", "home_team": "Home", "away_team": "Away",
            "kickoff_utc": dt("2026-12-16T15:00:00Z"),
            "market": "match_winner", "selection": "Home",
            "confidence_pct": 60, "source_refs": ["fixture-source:3"],
        }],
    )
    with pytest.raises(ValueError, match="supported Over 2.5"):
        unsupported.settle_over25_result(
            "winner-1", result_state="final", **common
        )



def test_in_memory_ledger_persists_across_method_connections():
    ledger = PredictionPerformanceLedger()
    publish(ledger)
    settle(ledger, "sel-1", "win", (2, 1))
    assert ledger.performance(report_date_wat="2026-12-16")["win"] == 1


def test_report_history_returns_original_selection_and_all_corrections(tmp_path):
    ledger = PredictionPerformanceLedger(tmp_path / "performance.sqlite")
    publish(ledger)
    first = settle(ledger, "sel-1", "win", (2, 1))
    ledger.append_settlement(
        "sel-1", status="loss", source_provenance="verified-results:corrected",
        settled_at_utc=dt("2026-12-16T20:00:00Z"),
        retrieved_at_utc=dt("2026-12-16T20:10:00Z"),
        home_goals=0, away_goals=1, correction_of_event_id=first["event_id"],
    )
    history = ledger.report_history("over25-2026-12-16")
    selection = history["selections"][0]
    assert selection["selection_id"] == "sel-1"
    assert selection["source_refs"] == ["fixture-source:1"]
    assert [event["status"] for event in selection["settlement_events"]] == ["win", "loss"]
    assert selection["settlement_events"][1]["correction_of_event_id"] == first["event_id"]



def _verified_consensus(*, match_id="match-1"):
    records = [
        MatchRecord(
            match_id=match_id, kickoff_utc=dt("2026-12-16T15:00:00Z"),
            competition="League One", home_team="Home A", away_team="Away A",
            home_goals=2, away_goals=1, source=source,
            retrieved_at_utc=dt("2026-12-16T20:05:00Z"),
            result_state="full_time",
        )
        for source in ("official-results-a", "independent-results-b")
    ]
    policy = ResultSourceTrustPolicy(
        trusted_source_ids=frozenset({"official-results-a", "independent-results-b"})
    )
    return reconcile_result_sources(records, policy)


def test_verified_consensus_settles_matching_published_over25_selection(tmp_path):
    ledger = PredictionPerformanceLedger(tmp_path / "performance.sqlite")
    publish(ledger)
    result = ledger.settle_over25_verified_consensus(
        "sel-1", consensus=_verified_consensus(),
        settled_at_utc=dt("2026-12-16T20:00:00Z"),
    )
    assert result["status"] == "settlement_appended"
    stats = ledger.performance(report_date_wat="2026-12-16")
    assert stats["win"] == 1
    history = ledger.report_history("over25-2026-12-16")
    provenance = history["selections"][0]["settlement_events"][0]["source_provenance"]
    assert "reconciled_result_consensus" in provenance
    assert "official-results-a" in provenance
    assert "independent-results-b" in provenance


def test_verified_consensus_rejects_different_fixture_identity(tmp_path):
    ledger = PredictionPerformanceLedger(tmp_path / "performance.sqlite")
    publish(ledger)
    with pytest.raises(ValueError, match="does not match the published fixture"):
        ledger.settle_over25_verified_consensus(
            "sel-1", consensus=_verified_consensus(match_id="different-match"),
            settled_at_utc=dt("2026-12-16T20:00:00Z"),
        )


@pytest.mark.parametrize(
    ("status", "score"),
    [("win", (1, 1)), ("loss", (2, 1))],
)
def test_direct_over25_settlement_rejects_status_inconsistent_with_score(
    tmp_path, status, score
):
    ledger = PredictionPerformanceLedger(tmp_path / "performance.sqlite")
    publish(ledger)
    with pytest.raises(ValueError, match="must agree with the recorded full-time score"):
        ledger.append_settlement(
            "sel-1", status=status, source_provenance="results:direct",
            settled_at_utc=dt("2026-12-16T20:00:00Z"),
            retrieved_at_utc=dt("2026-12-16T20:05:00Z"),
            home_goals=score[0], away_goals=score[1],
        )


def test_direct_over25_settlement_accepts_score_consistent_status(tmp_path):
    ledger = PredictionPerformanceLedger(tmp_path / "performance.sqlite")
    publish(ledger)
    result = ledger.append_settlement(
        "sel-1", status="win", source_provenance="results:direct",
        settled_at_utc=dt("2026-12-16T20:00:00Z"),
        retrieved_at_utc=dt("2026-12-16T20:05:00Z"),
        home_goals=2, away_goals=1,
    )
    assert result["status"] == "settlement_appended"
