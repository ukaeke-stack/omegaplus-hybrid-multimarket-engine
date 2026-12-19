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
from omegaplus_engine.strategy.verified_account_binary_adapter import build_verified_account_binary_forecasts

UTC = timezone.utc
ISSUED = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
KICKOFF = ISSUED + timedelta(days=1)
SETTLED = KICKOFF + timedelta(hours=4)


def _policy():
    return ResultSourceTrustPolicy(
        trusted_source_ids=frozenset({"official-a", "independent-b"}),
        minimum_independent_sources=2,
        source_independence_groups={"official-a": "group-a", "independent-b": "group-b"},
    )


def _authenticated_result(source):
    secret = (source + "-test-secret-material-32-bytes").encode()
    raw = json.dumps({"fixture": "match-1", "status": "FT", "score": [2, 1]}).encode()
    timestamp = str(int(SETTLED.timestamp()))
    signature = hmac.new(secret, timestamp.encode() + b"." + raw, hashlib.sha256).hexdigest()
    verified = HMACResultEvidenceVerifier({(source, "key-1"): secret}).verify(
        source_id=source, key_id="key-1", timestamp=timestamp,
        signature_hex=signature, raw_body=raw, now=SETTLED,
    )
    record = MatchRecord(
        match_id="match-1", kickoff_utc=KICKOFF, competition="Test League",
        home_team="Home", away_team="Away", home_goals=2, away_goals=1,
        source=source, retrieved_at_utc=SETTLED,
    )
    return AccountAuthenticatedFinalResult(
        canonical_match_id="match-1", competition="Test League",
        home_team="Home", away_team="Away", kickoff_utc=KICKOFF,
        final_status="FT", match_record=record, provider_payload=verified,
    )


def _verified_fixture(ledger, issued=ISSUED):
    ledger.record_published_forecast(
        "acct", "over_2_5", "candidate", "forecast-1",
        issued.isoformat().replace("+00:00", "Z"),
        {"model_fingerprint": "sha256:" + "a" * 64, "probability": 0.73},
    )
    ledger.record_fixture_binding(
        "acct", "forecast-1", canonical_match_id="match-1",
        competition="Test League", home_team="Home", away_team="Away",
        kickoff_utc=KICKOFF.isoformat().replace("+00:00", "Z"),
        mapping_provenance="reviewed-source-map", reviewed_by="reviewer-1",
        bound_at_utc=issued.isoformat().replace("+00:00", "Z"),
    )
    results = {"settlement-pending": [_authenticated_result("official-a"), _authenticated_result("independent-b")]}
    settlement = AccountBoundResultConsensusWriter(ledger=ledger, policy=_policy()).settle_forecast(
        account_id="acct", forecast_id="forecast-1", results=results["settlement-pending"],
        settled_at_utc=SETTLED.isoformat().replace("+00:00", "Z"),
    )
    settlement_id = settlement["settlement_id"]
    evidence = [{
        "settlement_id": settlement_id, "forecast_id": "forecast-1",
        "home_goals": 2, "away_goals": 1, "outcome": 1,
    }]
    results = {settlement_id: results["settlement-pending"]}
    return evidence, results


def _verifier(ledger):
    return AccountSettlementAuditVerifier(ledger=ledger, policy=_policy())


def test_adapter_requires_verified_audit_and_predeclared_fold():
    ledger = AccountScopedForecastLedger()
    evidence, results = _verified_fixture(ledger)
    rows = build_verified_account_binary_forecasts(
        ledger, _verifier(ledger), account_id="acct", market_id="over_2_5",
        candidate_id="candidate", settlement_evidence=evidence,
        authenticated_results=results, fold_assignments={"match-1": "fold-1"},
    )
    assert len(rows) == 1
    row = rows[0]
    assert row.match_id == "match-1"
    assert row.outcome is True
    assert row.probability == pytest.approx(0.73)
    assert row.model_fingerprint == "sha256:" + "a" * 64
    assert row.fold_id == "fold-1"
    assert row.forecasted_at_utc == ISSUED
    assert row.kickoff_utc == KICKOFF
    ledger.close()


def test_adapter_rejects_missing_fold_assignment():
    ledger = AccountScopedForecastLedger()
    evidence, results = _verified_fixture(ledger)
    with pytest.raises(ValueError, match="predeclared chronological fold"):
        build_verified_account_binary_forecasts(
            ledger, _verifier(ledger), account_id="acct", market_id="over_2_5",
            candidate_id="candidate", settlement_evidence=evidence,
            authenticated_results=results, fold_assignments={},
        )
    ledger.close()


def test_adapter_rejects_unverified_or_mismatched_report_evidence():
    ledger = AccountScopedForecastLedger()
    evidence, results = _verified_fixture(ledger)
    evidence[0]["outcome"] = 0
    with pytest.raises(PermissionError, match="report evidence"):
        build_verified_account_binary_forecasts(
            ledger, _verifier(ledger), account_id="acct", market_id="over_2_5",
            candidate_id="candidate", settlement_evidence=evidence,
            authenticated_results=results, fold_assignments={"match-1": "fold-1"},
        )
    ledger.close()


def test_adapter_rejects_post_kickoff_forecast_timestamp():
    ledger = AccountScopedForecastLedger()
    evidence, results = _verified_fixture(ledger, issued=KICKOFF + timedelta(minutes=1))
    with pytest.raises(ValueError, match="strictly before kickoff"):
        build_verified_account_binary_forecasts(
            ledger, _verifier(ledger), account_id="acct", market_id="over_2_5",
            candidate_id="candidate", settlement_evidence=evidence,
            authenticated_results=results, fold_assignments={"match-1": "fold-1"},
        )
    ledger.close()


def test_adapter_rejects_provenance_without_authenticated_source_records():
    ledger = AccountScopedForecastLedger()
    evidence, _ = _verified_fixture(ledger)
    with pytest.raises(PermissionError, match="authenticated independent"):
        build_verified_account_binary_forecasts(
            ledger, _verifier(ledger), account_id="acct", market_id="over_2_5",
            candidate_id="candidate", settlement_evidence=evidence,
            authenticated_results={}, fold_assignments={"match-1": "fold-1"},
        )
    ledger.close()


def test_adapter_rejects_conflicting_authenticated_source_scores():
    ledger = AccountScopedForecastLedger()
    evidence, results = _verified_fixture(ledger)
    settlement_id = evidence[0]["settlement_id"]
    original = results[settlement_id][1]
    bad_record = MatchRecord(
        match_id="match-1", kickoff_utc=KICKOFF, competition="Test League",
        home_team="Home", away_team="Away", home_goals=3, away_goals=1,
        source="independent-b", retrieved_at_utc=SETTLED,
    )
    with pytest.raises(PermissionError, match="signed provider payload"):
        AccountAuthenticatedFinalResult(
            canonical_match_id="match-1", competition="Test League",
            home_team="Home", away_team="Away", kickoff_utc=KICKOFF,
            final_status="FT", match_record=bad_record, provider_payload=original.provider_payload,
        )
    with pytest.raises(PermissionError, match="reconciliation failed"):
        build_verified_account_binary_forecasts(
            ledger, _verifier(ledger), account_id="acct", market_id="over_2_5",
            candidate_id="candidate", settlement_evidence=evidence,
            authenticated_results=results, fold_assignments={"match-1": "fold-1"},
        )
    ledger.close()
