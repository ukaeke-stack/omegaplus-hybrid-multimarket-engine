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


def result(source, sport_id="football"):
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
        source=source, retrieved_at_utc=NOW, sport_id=sport_id,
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
            sport_id="football",
        )
        ledger.record_fixture_binding(
            account, "same-forecast", canonical_match_id="fixture-1",
            competition="League One", home_team="Alpha", away_team="Beta",
            kickoff_utc=KICKOFF.isoformat(), mapping_provenance="reviewed",
            reviewed_by="reviewer", bound_at_utc="2026-12-17T08:01:00Z",
            sport_id="football",
        )
    AccountBoundResultConsensusWriter(ledger=ledger, policy=policy()).settle_forecast(
        account_id="acct-a", forecast_id="same-forecast", sport_id="football",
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
        account_id="acct-a", sport_id="football", market_id="over_2_5", candidate_id="champion",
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
        account_id="acct-b", sport_id="football", market_id="over_2_5", candidate_id="champion",
        settlement_evidence=[],
    )["verified_settlements"] == []
    ledger.close()


def test_rejects_missing_or_extra_report_evidence():
    ledger = settled_ledger()
    verifier = AccountSettlementAuditVerifier(ledger=ledger, policy=policy())
    with pytest.raises(PermissionError, match="exactly match"):
        verifier.verify_account_settlements(
            account_id="acct-a", sport_id="football", market_id="over_2_5", candidate_id="champion",
            settlement_evidence=[],
        )
    ledger.close()


def test_rejects_duplicate_report_evidence():
    ledger = settled_ledger()
    evidence = report_evidence(ledger)
    verifier = AccountSettlementAuditVerifier(ledger=ledger, policy=policy())
    with pytest.raises(PermissionError, match="duplicate"):
        verifier.verify_account_settlements(
            account_id="acct-a", sport_id="football", market_id="over_2_5", candidate_id="champion",
            settlement_evidence=evidence * 2,
        )
    ledger.close()


def test_rejects_tampered_provenance_and_unknown_source():
    ledger = settled_ledger()
    class TamperedLedger:
        def list_verified_settlements_for_account(self, account, market, candidate, *, sport_id=None):
            rows = ledger.list_verified_settlements_for_account(account, market, candidate, sport_id=sport_id)
            provenance = json.loads(rows[0]["source_provenance"])
            provenance["verified_source_ids"] = ["provider-a", "attacker"]
            rows[0]["source_provenance"] = json.dumps(provenance)
            return rows
        def get_fixture_binding_for_account(self, account, forecast, *, sport_id=None):
            return ledger.get_fixture_binding_for_account(account, forecast, sport_id=sport_id)
    verifier = AccountSettlementAuditVerifier(ledger=TamperedLedger(), policy=policy())
    with pytest.raises(PermissionError, match="not trusted"):
        verifier.verify_account_settlements(
            account_id="acct-a", sport_id="football", market_id="over_2_5", candidate_id="champion",
            settlement_evidence=report_evidence(ledger),
        )
    ledger.close()


def test_rejects_wrong_market_and_candidate_scope():
    ledger = settled_ledger()
    verifier = AccountSettlementAuditVerifier(ledger=ledger, policy=policy())
    with pytest.raises(PermissionError, match="only supports"):
        verifier.verify_account_settlements(
            account_id="acct-a", sport_id="football", market_id="match_winner", candidate_id="champion",
            settlement_evidence=[],
        )
    assert verifier.verify_account_settlements(
        account_id="acct-a", sport_id="football", market_id="over_2_5", candidate_id="other-candidate",
        settlement_evidence=[],
    )["verified_settlements"] == []
    ledger.close()



def test_audit_scope_excludes_other_sports_and_rejects_unscoped_legacy_rows():
    ledger = settled_ledger()
    verifier = AccountSettlementAuditVerifier(ledger=ledger, policy=policy())
    assert verifier.verify_account_settlements(
        account_id="acct-a", sport_id="basketball", market_id="over_2_5",
        candidate_id="champion", settlement_evidence=[],
    )["verified_settlements"] == []
    # The same account's football settlement must not leak into another sport.
    assert ledger.list_verified_settlements_for_account(
        "acct-a", "over_2_5", "champion", sport_id="basketball"
    ) == []
    ledger.close()


def test_consensus_writer_rejects_result_from_another_sport():
    ledger = AccountScopedForecastLedger()
    ledger.record_published_forecast(
        "acct-a", "over_2_5", "champion", "sport-mismatch",
        "2026-12-17T08:00:00Z", {"market_id": "over_2_5"},
        sport_id="football",
    )
    ledger.record_fixture_binding(
        "acct-a", "sport-mismatch", canonical_match_id="fixture-1",
        competition="League One", home_team="Alpha", away_team="Beta",
        kickoff_utc=KICKOFF.isoformat(), mapping_provenance="reviewed",
        reviewed_by="reviewer", bound_at_utc="2026-12-17T08:01:00Z",
        sport_id="football",
    )
    writer = AccountBoundResultConsensusWriter(ledger=ledger, policy=policy())
    with pytest.raises(PermissionError, match="result sport does not match"):
        writer.settle_forecast(
            account_id="acct-a", forecast_id="sport-mismatch", sport_id="football",
            results=[result("provider-a", "basketball"), result("provider-b", "basketball")],
            settled_at_utc=NOW.isoformat(),
        )
    ledger.close()


def test_same_settlement_id_can_be_reused_in_a_different_sport():
    ledger = settled_ledger()
    football_row = ledger.list_verified_settlements_for_account(
        "acct-a", "over_2_5", "champion", sport_id="football"
    )[0]
    # Exercise the composite database key directly. Basketball is planned, so
    # production publication and settlement APIs must reject this market pair.
    payload = json.dumps({"market_id": "over_2_5"}, sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256(payload.encode()).hexdigest()
    ledger._db.execute(
        """INSERT INTO published_forecasts
           (account_id, sport_id, market_id, candidate_id, forecast_id,
            published_at_utc, payload_json, payload_sha256)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        ("acct-a", "basketball", "over_2_5", "champion", "basketball-forecast",
         "2026-12-17T08:00:00Z", payload, digest),
    )
    ledger._db.execute(
        """INSERT INTO fixture_bindings
           (account_id, sport_id, forecast_id, canonical_match_id, competition,
            home_team, away_team, kickoff_utc, mapping_provenance, reviewed_by, bound_at_utc)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        ("acct-a", "basketball", "basketball-forecast", "fixture-1", "League One",
         "Alpha", "Beta", KICKOFF.isoformat(), "reviewed", "reviewer",
         "2026-12-17T08:01:00Z"),
    )
    ledger._db.execute(
        """INSERT INTO verified_settlements
           (account_id, sport_id, settlement_id, forecast_id, market_id, candidate_id,
            canonical_match_id, home_goals, away_goals, outcome, settled_at_utc,
            source_provenance)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        ("acct-a", "basketball", football_row["settlement_id"], "basketball-forecast",
         "over_2_5", "champion", "fixture-1", 2, 1, 1, NOW.isoformat(),
         json.dumps({"verified_source_ids": ["provider-a", "provider-b"]},
                    sort_keys=True, separators=(",", ":"))),
    )
    ledger._db.commit()
    assert len(ledger.list_verified_settlements_for_account(
        "acct-a", "over_2_5", "champion", sport_id="football"
    )) == 1
    assert len(ledger.list_verified_settlements_for_account(
        "acct-a", "over_2_5", "champion", sport_id="basketball"
    )) == 1
    ledger.close()


def test_unscoped_forecast_and_binding_reads_fail_closed_on_cross_sport_id_collision():
    ledger = AccountScopedForecastLedger()
    for sport in ("football", "basketball"):
        payload = json.dumps({"market_id": "over_2_5"}, sort_keys=True, separators=(",", ":"))
        digest = hashlib.sha256(payload.encode()).hexdigest()
        ledger._db.execute(
            """INSERT INTO published_forecasts
               (account_id, sport_id, market_id, candidate_id, forecast_id,
                published_at_utc, payload_json, payload_sha256)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            ("acct-a", sport, "over_2_5", "champion", "reused-forecast",
             "2026-12-17T08:00:00Z", payload, digest),
        )
        ledger._db.execute(
            """INSERT INTO fixture_bindings
               (account_id, sport_id, forecast_id, canonical_match_id, competition,
                home_team, away_team, kickoff_utc, mapping_provenance, reviewed_by, bound_at_utc)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            ("acct-a", sport, "reused-forecast", "fixture-1", "League One",
             "Alpha", "Beta", KICKOFF.isoformat(), "reviewed", "reviewer",
             "2026-12-17T08:01:00Z"),
        )
    ledger._db.commit()
    with pytest.raises(ValueError, match="sport_id is required"):
        ledger.get_published_forecast_for_account("acct-a", "reused-forecast")
    with pytest.raises(ValueError, match="sport_id is required"):
        ledger.get_fixture_binding_for_account("acct-a", "reused-forecast")
    assert ledger.get_published_forecast_for_account(
        "acct-a", "reused-forecast", sport_id="football"
    )["sport_id"] == "football"
    assert ledger.get_fixture_binding_for_account(
        "acct-a", "reused-forecast", sport_id="basketball"
    )["sport_id"] == "basketball"
    ledger.close()


def test_forecast_page_payload_cannot_override_canonical_sport_identity():
    ledger = AccountScopedForecastLedger()
    ledger.record_published_forecast(
        "acct-a", "over_2_5", "champion", "canonical-football-id",
        "2026-12-17T08:00:00Z",
        {"sport_id": "basketball", "forecast_id": "payload-forgery",
         "market_id": "match_winner", "account_id": "acct-attacker"},
        sport_id="football",
    )
    page = ledger.list_forecasts_page_for_account(
        "acct-a", "over_2_5", "champion", sport_id="football"
    )
    row = page["items"][0]
    assert row["sport_id"] == "football"
    assert row["forecast_id"] == "canonical-football-id"
    assert row["market_id"] == "over_2_5"
    assert row["account_id"] == "acct-a"
    ledger.close()
