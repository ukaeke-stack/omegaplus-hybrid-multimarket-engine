from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json

import pytest

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.result_evidence import HMACResultEvidenceVerifier, VerifiedResultPayload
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



def result_verifier():
    return HMACResultEvidenceVerifier({
        ("provider-a", "key-1"): b"provider-a-secret-material-32-bytes-minimum",
        ("provider-b", "key-1"): b"provider-b-secret-material-32-bytes-minimum",
    })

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



def test_rejects_manually_constructed_verified_payload():
    record = MatchRecord(
        match_id="fixture-1", kickoff_utc=KICKOFF, competition="League One",
        home_team="Alpha", away_team="Beta", home_goals=2, away_goals=1,
        source="provider-a", retrieved_at_utc=NOW,
    )
    fabricated = VerifiedResultPayload(
        source_id="provider-a", key_id="key-1", timestamp=str(int(NOW.timestamp())),
        raw_body=b'{"fixture":"fixture-1","status":"FT","score":[2,1]}',
        sha256=hashlib.sha256(b'{"fixture":"fixture-1","status":"FT","score":[2,1]}').hexdigest(),
        signature_hex="0" * 64, verified_at_utc=NOW,
    )
    with pytest.raises(PermissionError, match="issued by the configured result verifier"):
        AccountAuthenticatedFinalResult(
            canonical_match_id="fixture-1", competition="League One",
            home_team="Alpha", away_team="Beta", kickoff_utc=KICKOFF,
            final_status="FT", match_record=record, provider_payload=fabricated,
        )


def test_rejects_modified_verifier_payload_digest_before_settlement():
    ledger = AccountScopedForecastLedger()
    for account in ("acct-a",):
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
    forged = result("provider-a")
    object.__setattr__(forged.provider_payload, "sha256", "0" * 64)
    writer = AccountBoundResultConsensusWriter(ledger=ledger, policy=policy())
    with pytest.raises(PermissionError, match="unverified or modified"):
        writer.settle_forecast(
            account_id="acct-a", forecast_id="same-forecast",
            results=[forged, result("provider-b")], settled_at_utc=NOW.isoformat(),
        )
    ledger.close()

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
    verifier = AccountSettlementAuditVerifier(ledger=ledger, policy=policy(), result_verifier=result_verifier())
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
    verifier = AccountSettlementAuditVerifier(ledger=ledger, policy=policy(), result_verifier=result_verifier())
    assert verifier.verify_account_settlements(
        account_id="acct-b", market_id="over_2_5", candidate_id="champion",
        settlement_evidence=[],
    )["verified_settlements"] == []
    ledger.close()


def test_rejects_missing_or_extra_report_evidence():
    ledger = settled_ledger()
    verifier = AccountSettlementAuditVerifier(ledger=ledger, policy=policy(), result_verifier=result_verifier())
    with pytest.raises(PermissionError, match="exactly match"):
        verifier.verify_account_settlements(
            account_id="acct-a", market_id="over_2_5", candidate_id="champion",
            settlement_evidence=[],
        )
    ledger.close()


def test_rejects_duplicate_report_evidence():
    ledger = settled_ledger()
    evidence = report_evidence(ledger)
    verifier = AccountSettlementAuditVerifier(ledger=ledger, policy=policy(), result_verifier=result_verifier())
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
    verifier = AccountSettlementAuditVerifier(ledger=TamperedLedger(), policy=policy(), result_verifier=result_verifier())
    with pytest.raises(PermissionError, match="not trusted"):
        verifier.verify_account_settlements(
            account_id="acct-a", market_id="over_2_5", candidate_id="champion",
            settlement_evidence=report_evidence(ledger),
        )
    ledger.close()


def test_rejects_wrong_market_and_candidate_scope():
    ledger = settled_ledger()
    verifier = AccountSettlementAuditVerifier(ledger=ledger, policy=policy(), result_verifier=result_verifier())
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


def test_persisted_hmac_evidence_can_be_reverified_after_capture_window():
    source = "provider-a"
    secret = (source + "-secret-material-32-bytes-minimum").encode()
    raw = json.dumps(
        {"fixture": "fixture-1", "status": "FT", "score": (2, 1)}
    ).encode()
    timestamp = str(int(NOW.timestamp()))
    signature = hmac.new(
        secret, timestamp.encode() + b"." + raw, hashlib.sha256
    ).hexdigest()
    verifier_after_restart = HMACResultEvidenceVerifier(
        {(source, "key-1"): secret}, max_age_seconds=300
    )

    persisted = verifier_after_restart.verify_persisted_evidence(
        source_id=source,
        key_id="key-1",
        timestamp=timestamp,
        signature_hex=signature,
        raw_body=raw,
        verified_at_utc=NOW + timedelta(days=30),
    )

    assert persisted.has_valid_verification_seal()
    assert persisted.source_id == source
    assert persisted.sha256 == hashlib.sha256(raw).hexdigest()


def test_persisted_hmac_evidence_rejects_body_or_signature_tampering():
    source = "provider-a"
    secret = (source + "-secret-material-32-bytes-minimum").encode()
    raw = b'{"fixture":"fixture-1","status":"FT","score":[2,1]}'
    timestamp = str(int(NOW.timestamp()))
    signature = hmac.new(
        secret, timestamp.encode() + b"." + raw, hashlib.sha256
    ).hexdigest()
    verifier_after_restart = HMACResultEvidenceVerifier(
        {(source, "key-1"): secret}
    )

    with pytest.raises(PermissionError, match="signature verification failed"):
        verifier_after_restart.verify_persisted_evidence(
            source_id=source, key_id="key-1", timestamp=timestamp,
            signature_hex=signature, raw_body=raw + b" ",
            verified_at_utc=NOW + timedelta(days=30),
        )
    with pytest.raises(PermissionError, match="signature verification failed"):
        verifier_after_restart.verify_persisted_evidence(
            source_id=source, key_id="key-1", timestamp=timestamp,
            signature_hex="0" * 64, raw_body=raw,
            verified_at_utc=NOW + timedelta(days=30),
        )


def test_legacy_direct_settlement_write_is_rejected():
    ledger = AccountScopedForecastLedger()
    ledger.record_published_forecast(
        "acct-a", "over_2_5", "champion", "legacy-forecast",
        "2026-12-17T08:00:00Z", {"market_id": "over_2_5"},
    )
    ledger.record_fixture_binding(
        "acct-a", "legacy-forecast", canonical_match_id="fixture-1",
        competition="League One", home_team="Alpha", away_team="Beta",
        kickoff_utc=KICKOFF.isoformat(), mapping_provenance="reviewed",
        reviewed_by="reviewer", bound_at_utc="2026-12-17T08:01:00Z",
    )
    with pytest.raises(PermissionError, match="requires verifier-issued"):
        ledger.record_verified_settlement(
            account_id="acct-a", settlement_id="legacy-settle",
            forecast_id="legacy-forecast", market_id="over_2_5",
            candidate_id="champion", canonical_match_id="fixture-1",
            home_goals=2, away_goals=1, outcome=1,
            settled_at_utc=NOW.isoformat(),
            source_provenance={
                "verified_source_ids": ["provider-a", "provider-b"],
                "independence_group_ids": ["group-a", "group-b"],
            },
        )
    assert ledger.list_verified_settlements_for_account(
        "acct-a", "over_2_5", "champion"
    ) == []
    ledger.close()


def test_audit_rejects_tampered_persisted_provider_body():
    ledger = settled_ledger()
    row = ledger.list_verified_settlements_for_account(
        "acct-a", "over_2_5", "champion"
    )[0]
    evidence = ledger.list_settlement_provider_evidence("acct-a", row["settlement_id"])
    assert len(evidence) == 2
    # Use a proxy to model storage corruption without bypassing immutable DB triggers.
    class TamperedEvidenceLedger:
        def list_verified_settlements_for_account(self, account, market, candidate):
            return ledger.list_verified_settlements_for_account(account, market, candidate)
        def get_fixture_binding_for_account(self, account, forecast):
            return ledger.get_fixture_binding_for_account(account, forecast)
        def list_settlement_provider_evidence(self, account, settlement):
            rows = ledger.list_settlement_provider_evidence(account, settlement)
            rows[0]["raw_body"] = bytes(rows[0]["raw_body"]) + b" "
            return rows
    verifier = AccountSettlementAuditVerifier(
        ledger=TamperedEvidenceLedger(), policy=policy(),
        result_verifier=result_verifier(),
    )
    with pytest.raises(PermissionError, match="digest mismatch"):
        verifier.verify_account_settlements(
            account_id="acct-a", market_id="over_2_5", candidate_id="champion",
            settlement_evidence=report_evidence(ledger),
        )
    ledger.close()



def test_idempotent_settlement_retry_requires_identical_durable_evidence():
    ledger = settled_ledger()
    writer = AccountBoundResultConsensusWriter(ledger=ledger, policy=policy())
    reused = writer.settle_forecast(
        account_id="acct-a", forecast_id="same-forecast",
        results=[result("provider-a"), result("provider-b")],
        settled_at_utc=NOW.isoformat(),
    )
    assert reused["status"] == "existing_settlement_reused"
    row = ledger.list_verified_settlements_for_account(
        "acct-a", "over_2_5", "champion"
    )[0]
    assert len(ledger.list_settlement_provider_evidence(
        "acct-a", row["settlement_id"]
    )) == 2
    ledger.close()


def test_idempotent_retry_rejects_legacy_settlement_without_durable_evidence():
    ledger = settled_ledger()
    row = ledger.list_verified_settlements_for_account(
        "acct-a", "over_2_5", "champion"
    )[0]
    # Simulate a pre-evidence legacy database row; production triggers remain enabled
    # except for this controlled fixture mutation.
    ledger._db.execute("DROP TRIGGER settlement_provider_evidence_no_delete")
    ledger._db.execute(
        "DELETE FROM settlement_provider_evidence WHERE account_id=? AND settlement_id=?",
        ("acct-a", row["settlement_id"]),
    )
    ledger._db.execute("""
        CREATE TRIGGER settlement_provider_evidence_no_delete
        BEFORE DELETE ON settlement_provider_evidence BEGIN
            SELECT RAISE(ABORT, 'settlement provider evidence is immutable');
        END
    """)
    ledger._db.commit()
    writer = AccountBoundResultConsensusWriter(ledger=ledger, policy=policy())
    with pytest.raises(PermissionError, match="same complete authenticated provider evidence"):
        writer.settle_forecast(
            account_id="acct-a", forecast_id="same-forecast",
            results=[result("provider-a"), result("provider-b")],
            settled_at_utc=NOW.isoformat(),
        )
    ledger.close()
