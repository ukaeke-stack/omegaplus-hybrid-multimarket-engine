from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.results_verification import ResultSourceTrustPolicy
from omegaplus_engine.strategy.contracts import StrategyCandidate
from omegaplus_engine.strategy.shadow import ShadowForecastLedger
from omegaplus_engine.strategy.verified_shadow_settlement import (
    settle_shadow_from_verified_results,
)

UTC = timezone.utc
NOW = datetime(2026, 12, 18, 10, tzinfo=UTC)


def candidate(half_life):
    return StrategyCandidate(
        market_id="over_2_5",
        strategy_family="poisson_decay",
        parameters={"half_life_days": half_life, "prior_strength": 8},
        code_version="git:model-39-test",
        hypothesis="Verify result consensus before shadow settlement.",
    )


def make_records(score=(2, 1)):
    kickoff = NOW + timedelta(days=1)
    return [
        MatchRecord("fixture-39", kickoff, "League A", "Home", "Away",
                    score[0], score[1], source,
                    kickoff + timedelta(hours=3, minutes=index))
        for index, source in enumerate(("source-a", "source-b"))
    ]


def make_ledger():
    ledger = ShadowForecastLedger()
    item, benchmark = candidate(90), candidate(180)
    kickoff = NOW + timedelta(days=1)
    ledger.record_paired_forecast(
        item, benchmark, match_id="fixture-39", competition="League A",
        home_team="Home", away_team="Away", kickoff_utc=kickoff,
        forecast_at_utc=kickoff - timedelta(hours=2),
        candidate_frozen_at_utc=NOW,
        research_dataset_fingerprint="sha256:" + "a" * 64,
        candidate_probability=0.72, benchmark_probability=0.61,
    )
    return ledger, item


def test_only_agreed_allowlisted_sources_reach_shadow_settlement():
    ledger, item = make_ledger()
    policy = ResultSourceTrustPolicy(frozenset({"source-a", "source-b"}))
    result = settle_shadow_from_verified_results(
        ledger, item.market_id, item.candidate_id, make_records(), policy
    )
    assert result.status == "verified_settlement_recorded"
    audit = ledger.load_verified_settlement_audit()
    assert audit.verify()
    assert len(audit.entries) == 1
    assert audit.entries[0].event.event_type.value == "shadow_settlement_verified"
    assert audit.entries[0].event.fixture_ids == ("fixture-39",)
    assert result.source_ids == ("source-a", "source-b")
    assert result.policy_version == policy.policy_version
    assert result.consensus_fingerprint.startswith("sha256:")
    assert result.settlement_fingerprint.startswith("sha256:")
    ledger.close()


def test_source_disagreement_fails_before_any_settlement_is_written():
    ledger, item = make_ledger()
    records = make_records()
    records[1] = MatchRecord(
        records[1].match_id, records[1].kickoff_utc, records[1].competition,
        records[1].home_team, records[1].away_team, 0, 0,
        records[1].source, records[1].retrieved_at_utc,
    )
    policy = ResultSourceTrustPolicy(frozenset({"source-a", "source-b"}))
    with pytest.raises(ValueError, match="disagree on full-time score"):
        settle_shadow_from_verified_results(
            ledger, item.market_id, item.candidate_id, records, policy
        )
    assert ledger.count_settled_forecasts(item.market_id, item.candidate_id) == 0
    ledger.close()


def test_untrusted_source_fails_closed():
    ledger, item = make_ledger()
    policy = ResultSourceTrustPolicy(frozenset({"source-a", "source-c"}))
    with pytest.raises(ValueError, match="untrusted result source"):
        settle_shadow_from_verified_results(
            ledger, item.market_id, item.candidate_id, make_records(), policy
        )
    assert ledger.count_settled_forecasts(item.market_id, item.candidate_id) == 0
    ledger.close()


def test_missing_registered_forecast_does_not_create_settlement():
    ledger = ShadowForecastLedger()
    policy = ResultSourceTrustPolicy(frozenset({"source-a", "source-b"}))
    with pytest.raises(KeyError, match="no prospective shadow forecast"):
        settle_shadow_from_verified_results(
            ledger, "over_2_5", "missing-candidate", make_records(), policy
        )
    ledger.close()


def test_verified_settlement_retry_is_idempotent_and_does_not_duplicate_audit():
    ledger, item = make_ledger()
    policy = ResultSourceTrustPolicy(frozenset({"source-a", "source-b"}))
    first = settle_shadow_from_verified_results(
        ledger, item.market_id, item.candidate_id, make_records(), policy
    )
    second = settle_shadow_from_verified_results(
        ledger, item.market_id, item.candidate_id, make_records(), policy
    )
    assert first.settlement_fingerprint == second.settlement_fingerprint
    assert second.status == "existing_verified_settlement_reused"
    assert len(ledger.load_verified_settlement_audit().entries) == 1
    assert ledger.count_settled_forecasts(item.market_id, item.candidate_id) == 1
    ledger.close()


def test_audit_insert_failure_rolls_back_settlement_in_same_transaction():
    ledger, item = make_ledger()
    ledger._connection.execute("""
        CREATE TRIGGER force_audit_insert_failure
        BEFORE INSERT ON shadow_settlement_audit_entries
        BEGIN SELECT RAISE(ABORT, 'injected audit write failure'); END
    """)
    policy = ResultSourceTrustPolicy(frozenset({"source-a", "source-b"}))
    with pytest.raises(Exception, match="injected audit write failure"):
        settle_shadow_from_verified_results(
            ledger, item.market_id, item.candidate_id, make_records(), policy
        )
    assert ledger.count_settled_forecasts(item.market_id, item.candidate_id) == 0
    assert ledger.load_verified_settlement_audit().entries == ()
    ledger.close()


def test_settlement_audit_rejects_tampering_and_update():
    ledger, item = make_ledger()
    policy = ResultSourceTrustPolicy(frozenset({"source-a", "source-b"}))
    settle_shadow_from_verified_results(
        ledger, item.market_id, item.candidate_id, make_records(), policy
    )
    with pytest.raises(Exception, match="append-only"):
        ledger._connection.execute(
            "UPDATE shadow_settlement_audit_entries SET event_json='{}' WHERE sequence=1"
        )
    ledger._connection.execute("DROP TRIGGER shadow_settlement_audit_no_update")
    ledger._connection.execute(
        "UPDATE shadow_settlement_audit_entries SET event_json='{}' WHERE sequence=1"
    )
    with pytest.raises((ValueError, KeyError, TypeError)):
        ledger.load_verified_settlement_audit()
    ledger.close()


def test_cross_store_integrity_verifier_accepts_matching_settlement_and_audit():
    ledger, item = make_ledger()
    policy = ResultSourceTrustPolicy(frozenset({"source-a", "source-b"}))
    settle_shadow_from_verified_results(
        ledger, item.market_id, item.candidate_id, make_records(), policy
    )
    report = ledger.verify_verified_settlement_integrity()
    assert report["valid"] is True
    assert report["settlement_count"] == 1
    assert report["audit_event_count"] == 1
    assert report["matched_count"] == 1
    assert report["issues"] == []
    ledger.close()


def test_cross_store_integrity_verifier_detects_settlement_payload_tampering():
    ledger, item = make_ledger()
    policy = ResultSourceTrustPolicy(frozenset({"source-a", "source-b"}))
    settle_shadow_from_verified_results(
        ledger, item.market_id, item.candidate_id, make_records(), policy
    )
    ledger._connection.execute("DROP TRIGGER shadow_settlements_no_update")
    ledger._connection.execute(
        "UPDATE shadow_settlements SET payload_json='{ }' "
        "WHERE market_id=? AND candidate_id=? AND match_id=?",
        (item.market_id, item.candidate_id, "fixture-39"),
    )
    report = ledger.verify_verified_settlement_integrity()
    assert report["valid"] is False
    assert "settlement_payload_not_canonical" in report["issues"]
    assert "settlement_fingerprint_mismatch" in report["issues"]
    ledger.close()
