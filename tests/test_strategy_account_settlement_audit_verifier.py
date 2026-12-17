"""Tests for account-scoped persisted settlement audit verification."""
from datetime import datetime, timedelta, timezone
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


def setup():
    ledger = AccountScopedForecastLedger()
    for account in ("acct-a", "acct-b"):
        ledger.record_published_forecast(account, "over_2_5", "champion", "same-id",
            "2026-12-17T08:00:00Z", {})
        ledger.record_fixture_binding(account, "same-id", canonical_match_id="fixture-1",
            competition="League One", home_team="Alpha", away_team="Beta",
            kickoff_utc=KICKOFF.isoformat(), mapping_provenance="reviewed",
            reviewed_by="reviewer", bound_at_utc="2026-12-17T08:01:00Z")
    AccountBoundResultConsensusWriter(ledger=ledger, policy=policy()).settle_forecast(
        account_id="acct-a", forecast_id="same-id",
        results=[result("provider-a"), result("provider-b")], settled_at_utc=NOW.isoformat())
    return ledger


def evidence(ledger):
    row = ledger.list_verified_settlements_for_account("acct-a", "over_2_5", "champion")[0]
    return [{"settlement_id": row["settlement_id"], "forecast_id": row["forecast_id"],
             "home_goals": row["home_goals"], "away_goals": row["away_goals"],
             "outcome": row["outcome"]}]


def test_verifies_account_audit_and_returns_report_proof():
    ledger = setup()
    result = AccountSettlementAuditVerifier(ledger=ledger, policy=policy()).verify_account_settlements(
        account_id="acct-a", market_id="over_2_5", candidate_id="champion",
        settlement_evidence=evidence(ledger))
    assert result["status"] == "verified_audit_backed"
    proof = result["verified_settlements"][0]
    assert proof["verified_source_ids"] == ["provider-a", "provider-b"]
    assert proof["independence_group_ids"] == ["group-a", "group-b"]
    assert proof["verification"] == "verified"
    ledger.close()


def test_identical_forecast_id_does_not_leak_between_accounts():
    ledger = setup()
    verifier = AccountSettlementAuditVerifier(ledger=ledger, policy=policy())
    assert verifier.verify_account_settlements(account_id="acct-b", market_id="over_2_5",
        candidate_id="champion", settlement_evidence=[])["verified_settlements"] == []
    ledger.close()


def test_rejects_missing_or_duplicate_report_evidence():
    ledger = setup()
    verifier = AccountSettlementAuditVerifier(ledger=ledger, policy=policy())
    with pytest.raises(PermissionError, match="exactly match"):
        verifier.verify_account_settlements(account_id="acct-a", market_id="over_2_5",
            candidate_id="champion", settlement_evidence=[])
    ev = evidence(ledger)
    with pytest.raises(PermissionError, match="duplicate"):
        verifier.verify_account_settlements(account_id="acct-a", market_id="over_2_5",
            candidate_id="champion", settlement_evidence=ev + ev)
    ledger.close()


def test_rejects_tampered_untrusted_source_provenance():
    ledger = setup()
    class Tampered:
        def list_verified_settlements_for_account(self, account, market, candidate):
            rows = ledger.list_verified_settlements_for_account(account, market, candidate)
            p = json.loads(rows[0]["source_provenance"])
            p["verified_source_ids"] = ["provider-a", "attacker"]
            rows[0]["source_provenance"] = json.dumps(p)
            return rows
        def get_fixture_binding_for_account(self, account, forecast):
            return ledger.get_fixture_binding_for_account(account, forecast)
    verifier = AccountSettlementAuditVerifier(ledger=Tampered(), policy=policy())
    with pytest.raises(PermissionError, match="not trusted"):
        verifier.verify_account_settlements(account_id="acct-a", market_id="over_2_5",
            candidate_id="champion", settlement_evidence=evidence(ledger))
    ledger.close()


def test_rejects_wrong_market_and_candidate_isolation():
    ledger = setup()
    verifier = AccountSettlementAuditVerifier(ledger=ledger, policy=policy())
    with pytest.raises(PermissionError, match="only supports"):
        verifier.verify_account_settlements(account_id="acct-a", market_id="winner",
            candidate_id="champion", settlement_evidence=[])
    assert verifier.verify_account_settlements(account_id="acct-a", market_id="over_2_5",
        candidate_id="other", settlement_evidence=[])["verified_settlements"] == []
    ledger.close()
