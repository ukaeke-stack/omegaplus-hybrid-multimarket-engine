from datetime import datetime, timedelta, timezone
import sqlite3
import hashlib
import hmac
import json

import pytest

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.result_evidence import HMACResultEvidenceVerifier
from omegaplus_engine.data.results_verification import ResultSourceTrustPolicy
from omegaplus_engine.strategy.account_final_result_evidence import AccountAuthenticatedFinalResult
from omegaplus_engine.strategy.account_forecast_ledger import AccountScopedForecastLedger
from omegaplus_engine.strategy.account_result_consensus_writer import AccountBoundResultConsensusWriter
from omegaplus_engine.strategy.account_settlement_audit_verifier import AccountSettlementAuditVerifier

NOW = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)
KICKOFF = NOW - timedelta(hours=3)


def policy():
    return ResultSourceTrustPolicy(
        trusted_source_ids=frozenset({"provider-a", "provider-b"}),
        minimum_independent_sources=2,
        source_independence_groups={"provider-a": "group-a", "provider-b": "group-b"},
    )


def result(source):
    secret = (source + "-secret-material-32-bytes-minimum").encode()
    raw = json.dumps({"fixture": "fixture-1", "status": "FT", "score": (2, 1)}).encode()
    timestamp = str(int(NOW.timestamp()))
    signature = hmac.new(secret, timestamp.encode() + b"." + raw, hashlib.sha256).hexdigest()
    verified = HMACResultEvidenceVerifier({(source, "key-1"): secret}).verify(
        source_id=source, key_id="key-1", timestamp=timestamp,
        signature_hex=signature, raw_body=raw, now=NOW,
    )
    record = MatchRecord(
        match_id="fixture-1", kickoff_utc=KICKOFF, competition="League One",
        home_team="Alpha", away_team="Beta", home_goals=2, away_goals=1,
        source=source, retrieved_at_utc=NOW,
    )
    return AccountAuthenticatedFinalResult(
        canonical_match_id="fixture-1", competition="League One",
        home_team="Alpha", away_team="Beta", kickoff_utc=KICKOFF,
        final_status="FT", match_record=record, provider_payload=verified,
    )


def settled_ledger():
    ledger = AccountScopedForecastLedger()
    for account in ("acct-a", "acct-b"):
        ledger.record_published_forecast(
            account, "over_2_5", "champion", "same-forecast",
            "2026-12-17T08:00:00Z", {"market_id": "over_2_5"},
        )
        ledger.record_fixture_binding(
            account, "same-forecast", canonical_match_id="fixture-1",
            competition="League One", home_team="Alpha", away_team="Beta",
            kickoff_utc=KICKOFF.isoformat(), mapping_provenance="reviewed",
            reviewed_by="reviewer", bound_at_utc="2026-12-17T08:01:00Z",
        )
    AccountBoundResultConsensusWriter(ledger=ledger, policy=policy()).settle_forecast(
        account_id="acct-a", forecast_id="same-forecast",
        results=[result("provider-a"), result("provider-b")],
        settled_at_utc=NOW.isoformat(),
    )
    return ledger


def report_evidence(ledger):
    row = ledger.list_verified_settlements_for_account("acct-a", "over_2_5", "champion")[0]
    return [{"settlement_id": row["settlement_id"], "forecast_id": row["forecast_id"],
             "home_goals": row["home_goals"], "away_goals": row["away_goals"],
             "outcome": row["outcome"]}]


def test_verifies_exact_account_audit_and_emits_report_proof():
    ledger = settled_ledger()
    verifier = AccountSettlementAuditVerifier(ledger=ledger, policy=policy())
    result = verifier.verify_account_settlements(
        account_id="acct-a", market_id="over_2_5", candidate_id="champion",
        settlement_evidence=report_evidence(ledger),
    )
    assert result["status"] == "verified_audit_backed"
    proof = result["verified_settlements"][0]
    assert proof["account_id"] == "acct-a"
    assert proof["verification"] == "verified"
    assert proof["verified_source_ids"] == ["provider-a", "provider-b"]
    assert proof["independence_group_ids"] == ["group-a", "group-b"]
    assert proof["outcome"] == 1
    ledger.close()


def test_same_forecast_id_in_another_account_is_not_visible():
    ledger = settled_ledger()
    verifier = AccountSettlementAuditVerifier(ledger=ledger, policy=policy())
    assert verifier.verify_account_settlements(
        account_id="acct-b", market_id="over_2_5", candidate_id="champion",
        settlement_evidence=[],
    )["verified_settlements"] == []
    ledger.close()


def test_rejects_missing_or_extra_report_evidence():
    ledger = settled_ledger()
    verifier = AccountSettlementAuditVerifier(ledger=ledger, policy=policy())
    with pytest.raises(PermissionError, match="exactly match"):
        verifier.verify_account_settlements(
            account_id="acct-a", market_id="over_2_5", candidate_id="champion",
            settlement_evidence=[],
        )
    ledger.close()


def test_rejects_duplicate_report_evidence():
    ledger = settled_ledger()
    evidence = report_evidence(ledger)
    verifier = AccountSettlementAuditVerifier(ledger=ledger, policy=policy())
    with pytest.raises(PermissionError, match="duplicate"):
        verifier.verify_account_settlements(
            account_id="acct-a", market_id="over_2_5", candidate_id="champion",
            settlement_evidence=evidence * 2,
        )
    ledger.close()


def test_rejects_tampered_provenance_and_unknown_source():
    ledger = settled_ledger()
    class TamperedLedger:
        def list_verified_settlements_for_account(self, account, market, candidate):
            rows = ledger.list_verified_settlements_for_account(account, market, candidate)
            provenance = json.loads(rows[0]["source_provenance"])
            provenance["verified_source_ids"] = ["provider-a", "attacker"]
            rows[0]["source_provenance"] = json.dumps(provenance)
            return rows
        def get_fixture_binding_for_account(self, account, forecast):
            return ledger.get_fixture_binding_for_account(account, forecast)
    verifier = AccountSettlementAuditVerifier(ledger=TamperedLedger(), policy=policy())
    with pytest.raises(PermissionError, match="not trusted"):
        verifier.verify_account_settlements(
            account_id="acct-a", market_id="over_2_5", candidate_id="champion",
            settlement_evidence=report_evidence(ledger),
        )
    ledger.close()


def test_rejects_wrong_market_and_candidate_scope():
    ledger = settled_ledger()
    verifier = AccountSettlementAuditVerifier(ledger=ledger, policy=policy())
    with pytest.raises(PermissionError, match="only supports"):
        verifier.verify_account_settlements(
            account_id="acct-a", market_id="match_winner", candidate_id="champion",
            settlement_evidence=[],
        )
    assert verifier.verify_account_settlements(
        account_id="acct-a", market_id="over_2_5", candidate_id="other-candidate",
        settlement_evidence=[],
    )["verified_settlements"] == []
    ledger.close()


def test_writer_does_not_assume_champion_candidate_or_first_page():
    ledger = AccountScopedForecastLedger()
    ledger.record_published_forecast(
        "acct-a", "over_2_5", "candidate-v2", "custom-forecast",
        "2026-12-17T08:00:00Z", {"market_id": "over_2_5"},
    )
    ledger.record_fixture_binding(
        "acct-a", "custom-forecast", canonical_match_id="fixture-1",
        competition="League One", home_team="Alpha", away_team="Beta",
        kickoff_utc=KICKOFF.isoformat(), mapping_provenance="reviewed",
        reviewed_by="reviewer", bound_at_utc="2026-12-17T08:01:00Z",
    )
    settled = AccountBoundResultConsensusWriter(ledger=ledger, policy=policy()).settle_forecast(
        account_id="acct-a", forecast_id="custom-forecast",
        results=[result("provider-a"), result("provider-b")],
        settled_at_utc=NOW.isoformat(),
    )
    assert settled["status"] == "settlement_recorded"
    rows = ledger.list_verified_settlements_for_account("acct-a", "over_2_5", "candidate-v2")
    assert len(rows) == 1
    ledger.close()


def test_ledger_recomputes_over_2_5_outcome_and_checks_forecast_scope():
    ledger = AccountScopedForecastLedger()
    ledger.record_published_forecast(
        "acct-a", "over_2_5", "candidate-v2", "f-1",
        "2026-12-17T08:00:00Z", {"market_id": "over_2_5"},
    )
    ledger.record_fixture_binding(
        "acct-a", "f-1", canonical_match_id="fixture-1",
        competition="League One", home_team="Alpha", away_team="Beta",
        kickoff_utc=KICKOFF.isoformat(), mapping_provenance="reviewed",
        reviewed_by="reviewer", bound_at_utc="2026-12-17T08:01:00Z",
    )
    common = dict(
        account_id="acct-a", settlement_id="s-1", forecast_id="f-1",
        market_id="over_2_5", candidate_id="candidate-v2",
        canonical_match_id="fixture-1", home_goals=2, away_goals=1,
        settled_at_utc=NOW.isoformat(), source_provenance={"verified_source_ids": ["provider-a"]},
    )
    with pytest.raises(ValueError, match="does not match the Over 2.5 score"):
        ledger.record_verified_settlement(**common, outcome=0)
    with pytest.raises(ValueError, match="candidate"):
        ledger.record_verified_settlement(**{**common, "candidate_id": "other"}, outcome=1)
    ledger.record_verified_settlement(**common, outcome=1)
    assert ledger.list_verified_settlements_for_account(
        "acct-a", "over_2_5", "candidate-v2"
    )[0]["outcome"] == 1
    ledger.close()


def test_failed_settlement_write_leaves_no_partial_record_and_can_retry():
    ledger = AccountScopedForecastLedger()
    ledger.record_published_forecast(
        "acct-a", "over_2_5", "champion", "f-atomic",
        "2026-12-17T08:00:00Z", {"market_id": "over_2_5"},
    )
    ledger.record_fixture_binding(
        "acct-a", "f-atomic", canonical_match_id="fixture-1",
        competition="League One", home_team="Alpha", away_team="Beta",
        kickoff_utc=KICKOFF.isoformat(), mapping_provenance="reviewed",
        reviewed_by="reviewer", bound_at_utc="2026-12-17T08:01:00Z",
    )
    writer = AccountBoundResultConsensusWriter(ledger=ledger, policy=policy())
    ledger._db.execute("""
        CREATE TRIGGER inject_settlement_write_failure
        BEFORE INSERT ON verified_settlements
        BEGIN SELECT RAISE(ABORT, 'injected persistence failure'); END
    """)
    with pytest.raises(sqlite3.IntegrityError, match="injected persistence failure"):
        writer.settle_forecast(
            account_id="acct-a", forecast_id="f-atomic",
            results=[result("provider-a"), result("provider-b")],
            settled_at_utc=NOW.isoformat(),
        )
    assert ledger.list_verified_settlements_for_account(
        "acct-a", "over_2_5", "champion"
    ) == []
    ledger._db.execute("DROP TRIGGER inject_settlement_write_failure")
    retry = writer.settle_forecast(
        account_id="acct-a", forecast_id="f-atomic",
        results=[result("provider-a"), result("provider-b")],
        settled_at_utc=NOW.isoformat(),
    )
    assert retry["status"] == "settlement_recorded"
    assert len(ledger.list_verified_settlements_for_account(
        "acct-a", "over_2_5", "champion"
    )) == 1
    ledger.close()


def test_duplicate_settlement_delivery_is_idempotent():
    ledger = AccountScopedForecastLedger()
    ledger.record_published_forecast(
        "acct-a", "over_2_5", "champion", "f-duplicate",
        "2026-12-17T08:00:00Z", {"market_id": "over_2_5"},
    )
    ledger.record_fixture_binding(
        "acct-a", "f-duplicate", canonical_match_id="fixture-1",
        competition="League One", home_team="Alpha", away_team="Beta",
        kickoff_utc=KICKOFF.isoformat(), mapping_provenance="reviewed",
        reviewed_by="reviewer", bound_at_utc="2026-12-17T08:01:00Z",
    )
    writer = AccountBoundResultConsensusWriter(ledger=ledger, policy=policy())
    args = dict(
        account_id="acct-a", forecast_id="f-duplicate",
        results=[result("provider-a"), result("provider-b")],
        settled_at_utc=NOW.isoformat(),
    )
    first = writer.settle_forecast(**args)
    duplicate = writer.settle_forecast(**args)
    assert first["status"] == "settlement_recorded"
    assert duplicate["status"] == "existing_settlement_reused"
    assert len(ledger.list_verified_settlements_for_account(
        "acct-a", "over_2_5", "champion"
    )) == 1
    ledger.close()


def test_duplicate_delivery_after_database_reopen_reuses_persisted_settlement(tmp_path):
    database = tmp_path / "settlements.sqlite"
    ledger = AccountScopedForecastLedger(str(database))
    ledger.record_published_forecast(
        "acct-a", "over_2_5", "champion", "f-restart",
        "2026-12-17T08:00:00Z", {"market_id": "over_2_5"},
    )
    ledger.record_fixture_binding(
        "acct-a", "f-restart", canonical_match_id="fixture-1",
        competition="League One", home_team="Alpha", away_team="Beta",
        kickoff_utc=KICKOFF.isoformat(), mapping_provenance="reviewed",
        reviewed_by="reviewer", bound_at_utc="2026-12-17T08:01:00Z",
    )
    args = dict(
        account_id="acct-a", forecast_id="f-restart",
        results=[result("provider-a"), result("provider-b")],
        settled_at_utc=NOW.isoformat(),
    )
    first = AccountBoundResultConsensusWriter(
        ledger=ledger, policy=policy()
    ).settle_forecast(**args)
    ledger.close()

    reopened = AccountScopedForecastLedger(str(database))
    duplicate = AccountBoundResultConsensusWriter(
        ledger=reopened, policy=policy()
    ).settle_forecast(**args)
    assert first["status"] == "settlement_recorded"
    assert duplicate["status"] == "existing_settlement_reused"
    rows = reopened.list_verified_settlements_for_account(
        "acct-a", "over_2_5", "champion"
    )
    assert len(rows) == 1
    reopened.close()
