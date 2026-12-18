from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json

import pytest

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.ingest_evidence import ChronologyDecision, capture_raw_response
from omegaplus_engine.data.ingestion_boundary import IngestionBoundaryResult
from omegaplus_engine.data.raw_evidence_store import SQLiteRawEvidenceStore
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


def test_settlement_requires_and_verifies_persisted_raw_evidence(tmp_path):
    raw_store = SQLiteRawEvidenceStore(tmp_path / "raw.sqlite")
    verified_results = [result("provider-a"), result("provider-b")]
    for item in verified_results:
        captured = capture_raw_response(
            source_id=item.provider_payload.source_id,
            request_correlation_id=f"settlement-{item.provider_payload.source_id}",
            retrieved_at_utc=NOW,
            raw_body=item.provider_payload.raw_body,
            response_headers={"Content-Type": "application/json", "Authorization": "Bearer must-not-persist"},
        )
        raw_store.persist(
            IngestionBoundaryResult(
                evidence=captured,
                chronology=ChronologyDecision(True, None),
                published_at=None,
                kickoff_at=None,
            ),
            persisted_at_utc=NOW,
        )

    ledger = AccountScopedForecastLedger()
    ledger.record_published_forecast(
        "acct-trace", "over_2_5", "champion", "forecast-trace",
        "2026-12-17T08:00:00Z", {"market_id": "over_2_5"},
    )
    ledger.record_fixture_binding(
        "acct-trace", "forecast-trace", canonical_match_id="fixture-1",
        competition="League One", home_team="Alpha", away_team="Beta",
        kickoff_utc=KICKOFF.isoformat(), mapping_provenance="reviewed",
        reviewed_by="reviewer", bound_at_utc="2026-12-17T08:01:00Z",
    )
    writer = AccountBoundResultConsensusWriter(
        ledger=ledger, policy=policy(), raw_evidence_store=raw_store,
    )
    written = writer.settle_forecast(
        account_id="acct-trace", forecast_id="forecast-trace",
        results=verified_results, settled_at_utc=NOW.isoformat(),
    )
    row = ledger.list_verified_settlements_for_account(
        "acct-trace", "over_2_5", "champion"
    )[0]
    report = [{
        "settlement_id": row["settlement_id"], "forecast_id": row["forecast_id"],
        "home_goals": row["home_goals"], "away_goals": row["away_goals"],
        "outcome": row["outcome"],
    }]
    audit = AccountSettlementAuditVerifier(
        ledger=ledger, policy=policy(), raw_evidence_store=raw_store,
    ).verify_account_settlements(
        account_id="acct-trace", market_id="over_2_5",
        candidate_id="champion", settlement_evidence=report,
    )
    assert written["status"] == "settlement_recorded"
    proof = audit["verified_settlements"][0]
    assert proof["raw_evidence_traceability"] == "verified"
    assert len(proof["raw_evidence_ids"]) == 2
    assert raw_store.verify_integrity()
    ledger.close()


def test_audit_rejects_missing_persisted_raw_evidence_reference(tmp_path):
    raw_store = SQLiteRawEvidenceStore(tmp_path / "raw.sqlite")
    ledger = AccountScopedForecastLedger()
    ledger.record_published_forecast(
        "acct-no-evidence", "over_2_5", "champion", "forecast-no-evidence",
        "2026-12-17T08:00:00Z", {"market_id": "over_2_5"},
    )
    ledger.record_fixture_binding(
        "acct-no-evidence", "forecast-no-evidence", canonical_match_id="fixture-1",
        competition="League One", home_team="Alpha", away_team="Beta",
        kickoff_utc=KICKOFF.isoformat(), mapping_provenance="reviewed",
        reviewed_by="reviewer", bound_at_utc="2026-12-17T08:01:00Z",
    )
    AccountBoundResultConsensusWriter(
        ledger=ledger, policy=policy(),
    ).settle_forecast(
        account_id="acct-no-evidence", forecast_id="forecast-no-evidence",
        results=[result("provider-a"), result("provider-b")],
        settled_at_utc=NOW.isoformat(),
    )
    row = ledger.list_verified_settlements_for_account(
        "acct-no-evidence", "over_2_5", "champion"
    )[0]
    report = [{
        "settlement_id": row["settlement_id"], "forecast_id": row["forecast_id"],
        "home_goals": row["home_goals"], "away_goals": row["away_goals"],
        "outcome": row["outcome"],
    }]
    with pytest.raises(PermissionError, match="lacks persisted raw evidence"):
        AccountSettlementAuditVerifier(
            ledger=ledger, policy=policy(), raw_evidence_store=raw_store,
        ).verify_account_settlements(
            account_id="acct-no-evidence", market_id="over_2_5",
            candidate_id="champion", settlement_evidence=report,
        )
    ledger.close()
