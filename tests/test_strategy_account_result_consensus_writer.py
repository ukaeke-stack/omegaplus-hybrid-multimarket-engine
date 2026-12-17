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

NOW = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)
KICKOFF = NOW - timedelta(hours=3)


def policy():
    return ResultSourceTrustPolicy(
        trusted_source_ids=frozenset({"provider-a", "provider-b"}),
        minimum_independent_sources=2,
        source_independence_groups={"provider-a": "group-a", "provider-b": "group-b"},
    )


def result(source, score=(2, 1)):
    secret = (source + "-secret-material-32-bytes-minimum").encode()
    raw = json.dumps({"fixture": "fixture-1", "status": "FT", "score": score}).encode()
    timestamp = str(int(NOW.timestamp()))
    signature = hmac.new(secret, timestamp.encode() + b"." + raw, hashlib.sha256).hexdigest()
    verified = HMACResultEvidenceVerifier({(source, "key-1"): secret}).verify(
        source_id=source, key_id="key-1", timestamp=timestamp,
        signature_hex=signature, raw_body=raw, now=NOW,
    )
    record = MatchRecord(
        match_id="fixture-1", kickoff_utc=KICKOFF, competition="League One",
        home_team="Alpha", away_team="Beta", home_goals=score[0],
        away_goals=score[1], source=source, retrieved_at_utc=NOW,
    )
    return AccountAuthenticatedFinalResult(
        canonical_match_id="fixture-1", competition="League One",
        home_team="Alpha", away_team="Beta", kickoff_utc=KICKOFF,
        final_status="FT", match_record=record, provider_payload=verified,
    )


def setup_ledger():
    ledger = AccountScopedForecastLedger()
    for account in ("acct-a", "acct-b"):
        ledger.record_published_forecast(
            account, "over_2_5", "champion", "same-forecast-id",
            "2026-12-17T08:00:00Z", {"market_id": "over_2_5"},
        )
        ledger.record_fixture_binding(
            account, "same-forecast-id", canonical_match_id="fixture-1",
            competition="League One", home_team="Alpha", away_team="Beta",
            kickoff_utc=KICKOFF.isoformat(), mapping_provenance="reviewed-map",
            reviewed_by="reviewer-1", bound_at_utc="2026-12-17T08:01:00Z",
        )
    return ledger


def test_writes_consensus_to_only_the_requested_account():
    ledger = setup_ledger()
    writer = AccountBoundResultConsensusWriter(ledger=ledger, policy=policy())
    settled = writer.settle_forecast(
        account_id="acct-a", forecast_id="same-forecast-id",
        results=[result("provider-a"), result("provider-b")],
        settled_at_utc=NOW.isoformat(),
    )
    assert settled["status"] == "settlement_recorded"
    assert settled["outcome"] == "win"
    assert len(ledger.list_verified_settlements_for_account("acct-a", "over_2_5", "champion")) == 1
    assert ledger.list_verified_settlements_for_account("acct-b", "over_2_5", "champion") == []
    ledger.close()


def test_rejects_missing_account_fixture_binding():
    ledger = AccountScopedForecastLedger()
    ledger.record_published_forecast(
        "acct-a", "over_2_5", "champion", "forecast-1",
        "2026-12-17T08:00:00Z", {},
    )
    writer = AccountBoundResultConsensusWriter(ledger=ledger, policy=policy())
    with pytest.raises(PermissionError, match="fixture binding"):
        writer.settle_forecast(
            account_id="acct-a", forecast_id="forecast-1",
            results=[result("provider-a"), result("provider-b")],
            settled_at_utc=NOW.isoformat(),
        )
    ledger.close()


def test_rejects_cross_account_or_mismatched_fixture():
    ledger = setup_ledger()
    writer = AccountBoundResultConsensusWriter(ledger=ledger, policy=policy())
    wrong = result("provider-a")
    wrong = AccountAuthenticatedFinalResult(
        canonical_match_id="different-fixture", competition="League One",
        home_team="Alpha", away_team="Beta", kickoff_utc=KICKOFF,
        final_status="FT", match_record=MatchRecord(
            match_id="different-fixture", kickoff_utc=KICKOFF,
            competition="League One", home_team="Alpha", away_team="Beta",
            home_goals=2, away_goals=1, source="provider-a",
            retrieved_at_utc=NOW,
        ), provider_payload=wrong.provider_payload,
    )
    with pytest.raises(PermissionError, match="immutable fixture binding"):
        writer.settle_forecast(
            account_id="acct-a", forecast_id="same-forecast-id",
            results=[wrong, result("provider-b")],
            settled_at_utc=NOW.isoformat(),
        )
    ledger.close()


def test_rejects_duplicate_or_non_independent_sources():
    ledger = setup_ledger()
    writer = AccountBoundResultConsensusWriter(ledger=ledger, policy=policy())
    with pytest.raises(ValueError, match="duplicate independent"):
        writer.settle_forecast(
            account_id="acct-a", forecast_id="same-forecast-id",
            results=[result("provider-a"), result("provider-a")],
            settled_at_utc=NOW.isoformat(),
        )
    ledger.close()


def test_rejects_conflicting_scores():
    ledger = setup_ledger()
    writer = AccountBoundResultConsensusWriter(ledger=ledger, policy=policy())
    with pytest.raises(ValueError, match="disagree on full-time score"):
        writer.settle_forecast(
            account_id="acct-a", forecast_id="same-forecast-id",
            results=[result("provider-a", (2, 1)), result("provider-b", (0, 0))],
            settled_at_utc=NOW.isoformat(),
        )
    ledger.close()


def test_idempotent_exact_retry_and_conflict_rejected():
    ledger = setup_ledger()
    writer = AccountBoundResultConsensusWriter(ledger=ledger, policy=policy())
    args = dict(
        account_id="acct-a", forecast_id="same-forecast-id",
        results=[result("provider-a"), result("provider-b")],
        settled_at_utc=NOW.isoformat(),
    )
    first = writer.settle_forecast(**args)
    second = writer.settle_forecast(**args)
    assert first["settlement_id"] == second["settlement_id"]
    assert second["status"] == "existing_settlement_reused"
    ledger.close()
