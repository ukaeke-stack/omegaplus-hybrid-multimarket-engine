from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.data.results_verification import ResultSourceTrustPolicy
from omegaplus_engine.strategy.account_forecast_ledger import AccountScopedForecastLedger
from omegaplus_engine.strategy.account_settlement_audit_verifier import AccountSettlementAuditVerifier
from omegaplus_engine.strategy.verified_account_binary_adapter import (
    build_verified_account_binary_forecasts,
)

UTC = timezone.utc
ISSUED = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
KICKOFF = ISSUED + timedelta(days=1)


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
    ledger.record_verified_settlement(
        account_id="acct", settlement_id="settlement-1", forecast_id="forecast-1",
        market_id="over_2_5", candidate_id="candidate", canonical_match_id="match-1",
        home_goals=2, away_goals=1, outcome=1,
        settled_at_utc=(KICKOFF + timedelta(hours=3)).isoformat().replace("+00:00", "Z"),
        source_provenance={
            "verified_source_ids": ["official-a", "independent-b"],
            "independence_group_ids": ["group-a", "group-b"],
        },
    )
    return [{
        "settlement_id": "settlement-1", "forecast_id": "forecast-1",
        "home_goals": 2, "away_goals": 1, "outcome": 1,
    }]


def _verifier(ledger):
    policy = ResultSourceTrustPolicy(
        trusted_source_ids=frozenset({"official-a", "independent-b"}),
        minimum_independent_sources=2,
        source_independence_groups={
            "official-a": "group-a", "independent-b": "group-b",
        },
    )
    return AccountSettlementAuditVerifier(ledger=ledger, policy=policy)


def test_adapter_requires_verified_audit_and_predeclared_fold():
    ledger = AccountScopedForecastLedger()
    evidence = _verified_fixture(ledger)
    rows = build_verified_account_binary_forecasts(
        ledger, _verifier(ledger), account_id="acct", market_id="over_2_5",
        candidate_id="candidate", settlement_evidence=evidence,
        fold_assignments={"match-1": "fold-1"},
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
    evidence = _verified_fixture(ledger)
    with pytest.raises(ValueError, match="predeclared chronological fold"):
        build_verified_account_binary_forecasts(
            ledger, _verifier(ledger), account_id="acct", market_id="over_2_5",
            candidate_id="candidate", settlement_evidence=evidence,
            fold_assignments={},
        )
    ledger.close()


def test_adapter_rejects_unverified_or_mismatched_report_evidence():
    ledger = AccountScopedForecastLedger()
    evidence = _verified_fixture(ledger)
    evidence[0]["outcome"] = 0
    with pytest.raises(PermissionError, match="report evidence"):
        build_verified_account_binary_forecasts(
            ledger, _verifier(ledger), account_id="acct", market_id="over_2_5",
            candidate_id="candidate", settlement_evidence=evidence,
            fold_assignments={"match-1": "fold-1"},
        )
    ledger.close()


def test_adapter_rejects_post_kickoff_forecast_timestamp():
    ledger = AccountScopedForecastLedger()
    evidence = _verified_fixture(ledger, issued=KICKOFF + timedelta(minutes=1))
    with pytest.raises(ValueError, match="strictly before kickoff"):
        build_verified_account_binary_forecasts(
            ledger, _verifier(ledger), account_id="acct", market_id="over_2_5",
            candidate_id="candidate", settlement_evidence=evidence,
            fold_assignments={"match-1": "fold-1"},
        )
    ledger.close()



def test_adapter_rejects_verifier_bound_to_a_different_ledger():
    ledger = AccountScopedForecastLedger()
    other_ledger = AccountScopedForecastLedger()
    evidence = _verified_fixture(ledger)
    with pytest.raises(PermissionError, match="exact same ledger instance"):
        build_verified_account_binary_forecasts(
            other_ledger, _verifier(ledger), account_id="acct", market_id="over_2_5",
            candidate_id="candidate", settlement_evidence=evidence,
            fold_assignments={"match-1": "fold-1"},
        )
    ledger.close()
    other_ledger.close()


def test_adapter_rejects_published_payload_digest_mismatch():
    ledger = AccountScopedForecastLedger()
    evidence = _verified_fixture(ledger)
    ledger._db.execute("DROP TRIGGER published_forecasts_no_update")
    ledger._db.execute(
        "UPDATE published_forecasts SET payload_json=? WHERE account_id=? AND forecast_id=?",
        ('{"model_fingerprint":"sha256:forged","probability":0.99}', "acct", "forecast-1"),
    )
    ledger._db.commit()
    with pytest.raises(PermissionError, match="payload digest"):
        build_verified_account_binary_forecasts(
            ledger, _verifier(ledger), account_id="acct", market_id="over_2_5",
            candidate_id="candidate", settlement_evidence=evidence,
            fold_assignments={"match-1": "fold-1"},
        )
    ledger.close()



def test_adapter_rejects_duplicate_source_ids_in_settlement_provenance():
    ledger = AccountScopedForecastLedger()
    evidence = _verified_fixture(ledger)
    ledger._db.execute("DROP TRIGGER verified_settlements_no_update")
    ledger._db.execute(
        "UPDATE verified_settlements SET source_provenance=? WHERE account_id=? AND settlement_id=?",
        ('{"verified_source_ids":["official-a","official-a"],"independence_group_ids":["group-a"]}', "acct", "settlement-1"),
    )
    ledger._db.commit()
    with pytest.raises(PermissionError, match="duplicate source IDs"):
        build_verified_account_binary_forecasts(
            ledger, _verifier(ledger), account_id="acct", market_id="over_2_5",
            candidate_id="candidate", settlement_evidence=evidence,
            fold_assignments={"match-1": "fold-1"},
        )
    ledger.close()


def test_adapter_rejects_boolean_report_outcome_instead_of_integer():
    ledger = AccountScopedForecastLedger()
    evidence = _verified_fixture(ledger)
    evidence[0]["outcome"] = True
    with pytest.raises(PermissionError, match="report evidence"):
        build_verified_account_binary_forecasts(
            ledger, _verifier(ledger), account_id="acct", market_id="over_2_5",
            candidate_id="candidate", settlement_evidence=evidence,
            fold_assignments={"match-1": "fold-1"},
        )
    ledger.close()


def test_adapter_rejects_fold_assignment_keys_that_collide_after_normalization():
    ledger = AccountScopedForecastLedger()
    evidence = _verified_fixture(ledger)
    with pytest.raises(ValueError, match="collide after whitespace normalization"):
        build_verified_account_binary_forecasts(
            ledger, _verifier(ledger), account_id="acct", market_id="over_2_5",
            candidate_id="candidate", settlement_evidence=evidence,
            fold_assignments={"match-1": "fold-1", " match-1 ": "fold-2"},
        )
    ledger.close()


def test_adapter_rejects_boolean_outcome_in_verifier_proof(monkeypatch):
    ledger = AccountScopedForecastLedger()
    _verified_fixture(ledger)
    verifier = _verifier(ledger)
    monkeypatch.setattr(
        verifier,
        "verify_account_settlements",
        lambda **kwargs: {
            "status": "verified_audit_backed",
            "verified_settlements": [{
                "forecast_id": "forecast-1", "canonical_match_id": "match-1",
                "account_id": "acct", "verification": "verified", "outcome": True,
            }],
        },
    )
    with pytest.raises(ValueError, match="integer binary value"):
        build_verified_account_binary_forecasts(
            ledger, verifier, account_id="acct", market_id="over_2_5",
            candidate_id="candidate", settlement_evidence=[],
            fold_assignments={"match-1": "fold-1"},
        )
    ledger.close()
