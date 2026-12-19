from datetime import datetime, timedelta, timezone
import hashlib
import json

import pytest

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.results_verification import (
    ResultSourceTrustPolicy,
    VerifiedResultConsensus,
    reconcile_result_sources,
)
from omegaplus_engine.strategy.contracts import StrategyCandidate
from omegaplus_engine.strategy.shadow import ShadowForecastLedger

UTC = timezone.utc
KICKOFF = datetime(2026, 12, 1, 15, 0, tzinfo=UTC)


def result(source, *, home_goals=2, away_goals=1, match_id="fixture-1",
           home="Home FC", away="Away FC", kickoff=KICKOFF, retrieved=None):
    return MatchRecord(
        match_id=match_id, kickoff_utc=kickoff, competition="Premier Division",
        home_team=home, away_team=away, home_goals=home_goals, away_goals=away_goals,
        source=source, retrieved_at_utc=retrieved or kickoff + timedelta(hours=3),
    )


def policy():
    return ResultSourceTrustPolicy(frozenset({"provider-a", "provider-b", "provider-c"}))


def test_reconcile_requires_two_trusted_independent_sources_and_emits_fingerprint():
    consensus = reconcile_result_sources(
        [result("provider-a"), result("provider-b", retrieved=KICKOFF + timedelta(hours=4))],
        policy(),
    )
    assert consensus.source_ids == ("provider-a", "provider-b")
    assert consensus.match_record.over_2_5 is True
    assert consensus.match_record.source == f"consensus:{consensus.consensus_fingerprint}"
    assert consensus.match_record.retrieved_at_utc == KICKOFF + timedelta(hours=4)
    assert consensus.consensus_fingerprint.startswith("sha256:")


def test_reconcile_rejects_single_source_unknown_source_and_duplicate_source():
    with pytest.raises(ValueError, match="at least 2 independent"):
        reconcile_result_sources([result("provider-a")], policy())
    with pytest.raises(ValueError, match="untrusted result source"):
        reconcile_result_sources([result("provider-a"), result("unknown")], policy())
    with pytest.raises(ValueError, match="duplicate independent"):
        reconcile_result_sources([result("provider-a"), result("provider-a")], policy())


def test_reconcile_rejects_score_or_fixture_disagreement():
    with pytest.raises(ValueError, match="full-time score"):
        reconcile_result_sources(
            [result("provider-a"), result("provider-b", home_goals=1, away_goals=1)],
            policy(),
        )
    with pytest.raises(ValueError, match="fixture identity"):
        reconcile_result_sources(
            [result("provider-a"), result("provider-b", home="Other FC")],
            policy(),
        )


def test_reconcile_rejects_pre_kickoff_retrieval_and_malformed_scores():
    with pytest.raises(ValueError, match="retrieved before fixture kickoff"):
        reconcile_result_sources(
            [result("provider-a", retrieved=KICKOFF - timedelta(minutes=1)), result("provider-b")],
            policy(),
        )
    with pytest.raises(ValueError, match="non-negative integer"):
        reconcile_result_sources(
            [result("provider-a", home_goals=-1), result("provider-b", home_goals=-1)],
            policy(),
        )


def test_trust_policy_requires_at_least_two_sources():
    with pytest.raises(ValueError, match="at least 2"):
        ResultSourceTrustPolicy(frozenset({"provider-a"}), minimum_independent_sources=1)



def test_trust_policy_normalizes_source_identifiers_and_rejects_normalized_duplicates():
    configured = ResultSourceTrustPolicy(frozenset({" provider-a ", "provider-b"}))
    assert configured.trusted_source_ids == frozenset({"provider-a", "provider-b"})
    with pytest.raises(ValueError, match="unique after whitespace normalization"):
        ResultSourceTrustPolicy(frozenset({"provider-a", " provider-a "}))


def test_trust_policy_rejects_untrimmed_policy_version():
    with pytest.raises(ValueError, match="non-empty and trimmed"):
        ResultSourceTrustPolicy(
            frozenset({"provider-a", "provider-b"}),
            policy_version=" result-source-trust-v1 ",
        )


def test_trust_policy_rejects_scalar_string_instead_of_splitting_into_characters():
    with pytest.raises(ValueError, match="collection, not a scalar string"):
        ResultSourceTrustPolicy("provider-a")
    with pytest.raises(ValueError, match="collection, not a scalar string"):
        ResultSourceTrustPolicy(bytearray(b"provider-a"))
    with pytest.raises(ValueError, match="iterable of source identifiers"):
        ResultSourceTrustPolicy(None)



def test_shadow_settlement_accepts_reconciled_consensus_and_preserves_provenance():
    candidate = StrategyCandidate(
        market_id="over_2_5",
        strategy_family="poisson_decay",
        parameters={"half_life_days": 90},
        code_version="git:verified-consensus-test",
        hypothesis="Test verified result settlement boundary.",
    )
    benchmark = StrategyCandidate(
        market_id="over_2_5",
        strategy_family="poisson_decay",
        parameters={"half_life_days": 180},
        code_version="git:verified-consensus-test",
        hypothesis="Test benchmark strategy.",
    )
    ledger = ShadowForecastLedger()
    ledger.record_paired_forecast(
        candidate,
        benchmark,
        match_id="fixture-1",
        competition="Premier Division",
        home_team="Home FC",
        away_team="Away FC",
        kickoff_utc=KICKOFF,
        forecast_at_utc=KICKOFF - timedelta(hours=2),
        candidate_frozen_at_utc=KICKOFF - timedelta(days=1),
        research_dataset_fingerprint="sha256:" + "a" * 64,
        candidate_probability=0.7,
        benchmark_probability=0.6,
    )
    consensus = reconcile_result_sources(
        [result("provider-a"), result("provider-b")],
        policy(),
    )

    settled = ledger.settle_from_verified_consensus(
        "over_2_5", candidate.candidate_id, consensus
    )
    assert settled["status"] == "settlement_recorded"
    evidence = ledger.build_evidence(
        "over_2_5", candidate.candidate_id, benchmark_id=benchmark.candidate_id
    )
    assert evidence["evidence"].settled_count == 1
    settlement_row = ledger._connection.execute(
        "SELECT source_provenance FROM shadow_settlements"
    ).fetchone()
    assert consensus.consensus_fingerprint in settlement_row["source_provenance"]
    assert "provider-a" in settlement_row["source_provenance"]
    assert "provider-b" in settlement_row["source_provenance"]
    assert "evidence_records" in settlement_row["source_provenance"]
    audit = ledger.audit_settlement_integrity("over_2_5", candidate.candidate_id)
    assert audit["valid"] is True
    assert audit["settlement_count"] == 1

    # Reconstruct the consensus from persisted provenance for a later audit.
    stored = settlement_row["source_provenance"]
    prefix = "verified-consensus:"
    assert stored.startswith(prefix)
    snapshot = json.loads(stored[len(prefix):])
    evidence_records = tuple(
        MatchRecord(
            match_id=item["match_id"],
            kickoff_utc=datetime.fromisoformat(item["kickoff_utc"]),
            competition=item["competition"],
            home_team=item["home_team"],
            away_team=item["away_team"],
            home_goals=item["home_goals"],
            away_goals=item["away_goals"],
            source=item["source_id"],
            retrieved_at_utc=datetime.fromisoformat(item["retrieved_at_utc"]),
        )
        for item in snapshot["evidence_records"]
    )
    first = evidence_records[0]
    canonical = MatchRecord(
        match_id=first.match_id,
        kickoff_utc=first.kickoff_utc,
        competition=first.competition,
        home_team=first.home_team,
        away_team=first.away_team,
        home_goals=first.home_goals,
        away_goals=first.away_goals,
        source=f"consensus:{snapshot['consensus_fingerprint']}",
        retrieved_at_utc=max(item.retrieved_at_utc for item in evidence_records),
    )
    restored = VerifiedResultConsensus(
        match_record=canonical,
        source_ids=tuple(snapshot["source_ids"]),
        consensus_fingerprint=snapshot["consensus_fingerprint"],
        policy_version=snapshot["policy_version"],
        evidence_records=evidence_records,
    )
    assert restored.consensus_fingerprint == consensus.consensus_fingerprint

    # Tamper with the persisted evidence, then recompute the outer settlement
    # fingerprint. The audit must still detect the invalid inner consensus.
    tampered = json.loads(stored[len(prefix):])
    tampered["evidence_records"][0]["home_goals"] += 1
    tampered_provenance = prefix + json.dumps(
        tampered, sort_keys=True, separators=(",", ":")
    )
    persisted = ledger._connection.execute(
        "SELECT * FROM shadow_settlements"
    ).fetchone()
    payload = {
        "market_id": persisted["market_id"],
        "candidate_id": persisted["candidate_id"],
        "match_id": persisted["match_id"],
        "outcome": persisted["outcome"],
        "source_provenance": tampered_provenance,
        "settled_at_utc": persisted["settled_at_utc"],
        "retrieved_at_utc": persisted["retrieved_at_utc"],
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
    fingerprint = "sha256:" + hashlib.sha256(encoded.encode("utf-8")).hexdigest()
    # Simulate out-of-band database-file tampering that bypasses the
    # application-level immutability trigger; the audit remains the backstop.
    ledger._connection.execute("DROP TRIGGER shadow_settlements_no_update")
    ledger._connection.execute(
        "UPDATE shadow_settlements SET source_provenance=?, payload_json=?, "
        "settlement_fingerprint=?",
        (tampered_provenance, encoded, fingerprint),
    )
    ledger._connection.commit()
    tampered_audit = ledger.audit_settlement_integrity(
        "over_2_5", candidate.candidate_id
    )
    assert tampered_audit["valid"] is False
    assert any(
        "disagree on full-time score" in item["error"]
        for item in tampered_audit["errors"]
    )
    ledger.close()


def test_shadow_settlement_rejects_unverified_match_record_at_consensus_boundary():
    candidate = StrategyCandidate(
        market_id="over_2_5",
        strategy_family="poisson_decay",
        parameters={"half_life_days": 90},
        code_version="git:verified-consensus-test",
        hypothesis="Test verified result settlement boundary.",
    )
    ledger = ShadowForecastLedger()
    with pytest.raises(ValueError, match="VerifiedResultConsensus"):
        ledger.settle_from_verified_consensus(
            "over_2_5", candidate.candidate_id, result("provider-a")
        )
    ledger.close()


def test_reconcile_rejects_invalid_records_container():
    with pytest.raises(ValueError, match="not scalar text"):
        reconcile_result_sources("not records", policy())
    with pytest.raises(ValueError, match="iterable of MatchRecord"):
        reconcile_result_sources(None, policy())



def test_shadow_settlement_rejects_malformed_consensus_provenance_metadata():
    from dataclasses import replace

    candidate = StrategyCandidate(
        market_id="over_2_5",
        strategy_family="poisson_decay",
        parameters={"half_life_days": 90},
        code_version="git:verified-consensus-validation",
        hypothesis="Validate consensus provenance metadata.",
    )
    ledger = ShadowForecastLedger()
    valid = reconcile_result_sources(
        [result("provider-a"), result("provider-b")], policy()
    )
    malformed_changes = [
        {"consensus_fingerprint": "sha256:" + "G" * 64},
        {"source_ids": ("provider-b", "provider-a")},
        {"source_ids": ("provider-a", " provider-b")},
        {"policy_version": " result-source-trust-v1 "},
    ]
    for changes in malformed_changes:
        with pytest.raises(ValueError):
            consensus = replace(valid, **changes)
            ledger.settle_from_verified_consensus(
                "over_2_5", candidate.candidate_id, consensus
            )
    ledger.close()


def test_verified_consensus_rejects_forged_or_malformed_metadata_at_construction():
    from dataclasses import replace
    from omegaplus_engine.data.results_verification import VerifiedResultConsensus

    valid = reconcile_result_sources(
        [result("provider-a"), result("provider-b")], policy()
    )
    invalid = [
        {"consensus_fingerprint": "sha256:" + "G" * 64},
        {"policy_version": " untrimmed "},
        {"source_ids": ("provider-b", "provider-a")},
        {"source_ids": ("provider-a", "provider-a")},
        {"source_ids": ["provider-a", "provider-b"]},
        {"match_record": result("provider-a")},
    ]
    for changes in invalid:
        with pytest.raises(ValueError):
            replace(valid, **changes)


def test_verified_consensus_recomputes_fingerprint_from_retained_evidence():
    from dataclasses import replace

    valid = reconcile_result_sources(
        [result("provider-a"), result("provider-b")], policy()
    )
    altered = replace(valid.evidence_records[0], home_goals=3)
    with pytest.raises(ValueError, match="disagree on full-time score"):
        replace(valid, evidence_records=(altered, valid.evidence_records[1]))

    with pytest.raises(ValueError, match="fingerprint does not match"):
        replace(valid, consensus_fingerprint="sha256:" + "0" * 64)


def test_verified_consensus_rejects_missing_or_relabelled_evidence():
    from dataclasses import replace

    valid = reconcile_result_sources(
        [result("provider-a"), result("provider-b")], policy()
    )
    with pytest.raises(ValueError, match="at least two"):
        replace(valid, evidence_records=(valid.evidence_records[0],))
    with pytest.raises(ValueError, match="source_ids must exactly match"):
        replace(valid, source_ids=("provider-a", "provider-c"))


def test_persisted_consensus_snapshot_rejects_tampered_score_source_and_timestamp():
    from dataclasses import replace

    valid = reconcile_result_sources(
        [result("provider-a"), result("provider-b")], policy()
    )
    snapshot = {
        "consensus_fingerprint": valid.consensus_fingerprint,
        "policy_version": valid.policy_version,
        "source_ids": list(valid.source_ids),
        "evidence_records": [
            {
                "source_id": item.source,
                "match_id": item.match_id,
                "competition": item.competition,
                "home_team": item.home_team,
                "away_team": item.away_team,
                "kickoff_utc": item.kickoff_utc.isoformat(),
                "home_goals": item.home_goals,
                "away_goals": item.away_goals,
                "retrieved_at_utc": item.retrieved_at_utc.isoformat(),
            }
            for item in valid.evidence_records
        ],
    }

    def restore(data):
        records = tuple(
            MatchRecord(
                match_id=item["match_id"],
                kickoff_utc=datetime.fromisoformat(item["kickoff_utc"]),
                competition=item["competition"],
                home_team=item["home_team"],
                away_team=item["away_team"],
                home_goals=item["home_goals"],
                away_goals=item["away_goals"],
                source=item["source_id"],
                retrieved_at_utc=datetime.fromisoformat(item["retrieved_at_utc"]),
            )
            for item in data["evidence_records"]
        )
        first = records[0]
        canonical = MatchRecord(
            match_id=first.match_id, kickoff_utc=first.kickoff_utc,
            competition=first.competition, home_team=first.home_team,
            away_team=first.away_team, home_goals=first.home_goals,
            away_goals=first.away_goals,
            source=f"consensus:{data['consensus_fingerprint']}",
            retrieved_at_utc=max(item.retrieved_at_utc for item in records),
        )
        return VerifiedResultConsensus(
            match_record=canonical, source_ids=tuple(data["source_ids"]),
            consensus_fingerprint=data["consensus_fingerprint"],
            policy_version=data["policy_version"], evidence_records=records,
        )

    assert restore(json.loads(json.dumps(snapshot))).consensus_fingerprint == valid.consensus_fingerprint
    tampered_score = json.loads(json.dumps(snapshot))
    tampered_score["evidence_records"][0]["home_goals"] += 1
    with pytest.raises(ValueError, match="disagree on full-time score"):
        restore(tampered_score)

    tampered_source = json.loads(json.dumps(snapshot))
    tampered_source["evidence_records"][0]["source_id"] = "provider-c"
    with pytest.raises(ValueError, match="source_ids must exactly match"):
        restore(tampered_source)

    tampered_time = json.loads(json.dumps(snapshot))
    tampered_time["evidence_records"][0]["retrieved_at_utc"] = (
        KICKOFF + timedelta(hours=9)
    ).isoformat()
    with pytest.raises(ValueError, match="fingerprint does not match"):
        restore(tampered_time)

def test_verified_consensus_rejects_retrieval_before_kickoff():
    from dataclasses import replace

    valid = reconcile_result_sources(
        [result("provider-a"), result("provider-b")], policy()
    )
    malformed_record = replace(
        valid.match_record,
        retrieved_at_utc=KICKOFF - timedelta(seconds=1),
    )
    with pytest.raises(ValueError, match="canonical match_record does not match retained source evidence"):
        replace(valid, match_record=malformed_record)
