from datetime import datetime, timedelta, timezone
import hashlib
import hmac

import pytest

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.result_evidence import HMACResultEvidenceVerifier
from omegaplus_engine.data.results_verification import ResultSourceTrustPolicy
from omegaplus_engine.data.result_revision_consensus_ledger import ResultRevisionConsensusLedger

UTC = timezone.utc
KICKOFF = datetime(2026, 12, 20, 15, 0, tzinfo=UTC)


def record(source, home=2, away=1, retrieved=KICKOFF + timedelta(hours=3),
           home_team="Home FC", away_team="Away FC", competition="Premier Division"):
    return MatchRecord(
        match_id="canonical-fixture-1", kickoff_utc=KICKOFF,
        competition=competition, home_team=home_team, away_team=away_team,
        home_goals=home, away_goals=away, source=source,
        retrieved_at_utc=retrieved,
    )


def policy(groups=None):
    return ResultSourceTrustPolicy(
        frozenset({"source-a", "source-b", "source-c"}),
        source_independence_groups=groups,
    )


def test_two_independent_agreeing_sources_create_consensus(tmp_path):
    ledger = ResultRevisionConsensusLedger(tmp_path / "results.sqlite")
    ledger.append(record("source-a"), policy())
    ledger.append(record("source-b", retrieved=KICKOFF + timedelta(hours=4)), policy())
    decision = ledger.evaluate("canonical-fixture-1", policy())
    assert decision.status == "consensus"
    assert decision.reason_code == "independent_sources_agree"
    assert decision.score == (2, 1)
    assert decision.latest_source_ids == ("source-a", "source-b")
    assert decision.research_eligible is False
    assert decision.consensus_fingerprint.startswith("sha256:")


def test_score_conflict_blocks_consensus_and_preserves_both_observations(tmp_path):
    ledger = ResultRevisionConsensusLedger(tmp_path / "results.sqlite")
    ledger.append(record("source-a", home=2), policy())
    ledger.append(record("source-b", home=1), policy())
    decision = ledger.evaluate("canonical-fixture-1", policy())
    assert (decision.status, decision.reason_code) == ("conflict", "score_conflict")
    assert len(ledger.history("canonical-fixture-1")) == 2


def test_corrected_source_result_is_appended_and_can_resolve_conflict(tmp_path):
    ledger = ResultRevisionConsensusLedger(tmp_path / "results.sqlite")
    ledger.append(record("source-a", home=2), policy())
    ledger.append(record("source-b", home=1), policy())
    conflict = ledger.evaluate("canonical-fixture-1", policy())
    correction = ledger.append(
        record("source-b", home=2, retrieved=KICKOFF + timedelta(hours=5)), policy()
    )
    resolved = ledger.evaluate("canonical-fixture-1", policy())
    assert conflict.status == "conflict"
    assert correction.source_revision == 2
    assert not correction.duplicate
    assert resolved.status == "consensus"
    assert resolved.score == (2, 1)
    assert len(ledger.history("canonical-fixture-1")) == 3


def test_exact_duplicate_observation_is_idempotent(tmp_path):
    ledger = ResultRevisionConsensusLedger(tmp_path / "results.sqlite")
    first = ledger.append(record("source-a"), policy())
    duplicate = ledger.append(record("source-a"), policy())
    assert first.observation_fingerprint == duplicate.observation_fingerprint
    assert duplicate.duplicate
    assert duplicate.source_revision == 1
    assert len(ledger.history("canonical-fixture-1")) == 1


def test_same_independence_group_does_not_count_as_two_sources(tmp_path):
    grouped = policy({"source-a": "shared", "source-b": "shared", "source-c": "independent"})
    ledger = ResultRevisionConsensusLedger(tmp_path / "results.sqlite")
    ledger.append(record("source-a"), grouped)
    ledger.append(record("source-b"), grouped)
    decision = ledger.evaluate("canonical-fixture-1", grouped)
    assert decision.status == "pending"
    assert decision.reason_code == "insufficient_independent_sources"


def test_fixture_identity_conflict_blocks_score_consensus(tmp_path):
    ledger = ResultRevisionConsensusLedger(tmp_path / "results.sqlite")
    ledger.append(record("source-a"), policy())
    ledger.append(record("source-b", home_team="Different Home FC"), policy())
    decision = ledger.evaluate("canonical-fixture-1", policy())
    assert decision.status == "conflict"
    assert decision.reason_code == "fixture_identity_conflict"


def test_untrusted_sources_and_invalid_times_fail_closed(tmp_path):
    ledger = ResultRevisionConsensusLedger(tmp_path / "results.sqlite")
    with pytest.raises(ValueError, match="untrusted"):
        ledger.append(record("unknown"), policy())
    invalid = record("source-a", retrieved=KICKOFF - timedelta(seconds=1))
    with pytest.raises(ValueError, match="cannot precede kickoff"):
        ledger.append(invalid, policy())


def test_history_is_append_only(tmp_path):
    ledger = ResultRevisionConsensusLedger(tmp_path / "results.sqlite")
    ledger.append(record("source-a"), policy())
    with ledger._connect() as db:
        with pytest.raises(Exception, match="append-only"):
            db.execute("UPDATE result_observations SET home_goals=9")


def test_new_policy_version_does_not_mix_old_observations(tmp_path):
    ledger = ResultRevisionConsensusLedger(tmp_path / "results.sqlite")
    old = policy()
    new = ResultSourceTrustPolicy(
        old.trusted_source_ids, policy_version="result-source-trust-v2"
    )
    ledger.append(record("source-a"), old)
    assert ledger.evaluate("canonical-fixture-1", new).reason_code == "no_observations"


def test_verified_prospective_gate_is_required_before_revision_ledger_append(tmp_path):
    import hashlib
    import hmac
    from omegaplus_engine.data.result_evidence import HMACResultEvidenceVerifier
    from omegaplus_engine.data.result_poll_ledger import ResultPollLedger
    from omegaplus_engine.data.verified_result_binding_gate import ProviderFixtureBindingRegistry
    from omegaplus_engine.data.result_revision_consensus_ledger import ingest_verified_result_observation

    now = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)
    secret = b"test-only-secret-material-at-least-32-bytes"
    body = b'{"fixture_id":"provider-fixture-1","status":"completed","competition":"Premier Division","home_team":"Home FC","away_team":"Away FC","kickoff_utc":"2026-12-20T15:00:00Z","score":{"home":2,"away":1}}'
    timestamp = str(int(now.timestamp()))
    signature = hmac.new(secret, timestamp.encode() + b"." + body, hashlib.sha256).hexdigest()
    payload = HMACResultEvidenceVerifier({("source-a", "key-1"): secret}).verify(
        source_id="source-a", key_id="key-1", timestamp=timestamp,
        signature_hex=signature, raw_body=body, now=now,
    )
    polls = ResultPollLedger(tmp_path / "polls.sqlite")
    polls.append(
        provider_id="source-a", provider_fixture_id="provider-fixture-1",
        canonical_fixture_id="canonical-fixture-1",
        request_started_at_utc=now - timedelta(seconds=2),
        response_received_at_utc=now,
        ledger_append_started_at_utc=now + timedelta(seconds=1),
        source_endpoint="https://provider.example/results", http_status=200,
        raw_payload=body, result_state="completed",
        provenance={
            "adapter": "test", "schema": "v1",
            "signature_key_id": payload.key_id,
            "signature_timestamp": payload.timestamp,
            "signature_sha256": payload.signature_sha256,
        }, collection_kind="prospective",
    )
    bindings = ProviderFixtureBindingRegistry(tmp_path / "bindings.sqlite")
    bindings.review(
        provider_id="source-a", provider_fixture_id="provider-fixture-1",
        canonical_fixture_id="canonical-fixture-1", status="active",
        reviewed_by="reviewer", reviewed_at_utc=now,
    )
    ledger = ResultRevisionConsensusLedger(tmp_path / "consensus.sqlite")
    record = MatchRecord(
        match_id="canonical-fixture-1", kickoff_utc=KICKOFF,
        competition="Premier Division", home_team="Home FC", away_team="Away FC",
        home_goals=2, away_goals=1, source="source-a",
        retrieved_at_utc=now,
    )
    result = ingest_verified_result_observation(
        poll_ledger=polls, binding_registry=bindings, consensus_ledger=ledger,
        provider_id="source-a", provider_fixture_id="provider-fixture-1",
        verified_payload=payload, cutoff_utc=now + timedelta(minutes=1),
        record=record, trust_policy=policy(),
    )
    assert result.reason_code == "verified_observation_appended"
    assert result.observation_receipt is not None
    assert result.gate_decision.gate_passed
    assert result.observation_receipt.fixture_id == "canonical-fixture-1"
    assert result.observation_receipt.source_id == "source-a"

    mismatched_record = MatchRecord(
        match_id="canonical-fixture-1", kickoff_utc=KICKOFF,
        competition="Premier Division", home_team="Home FC", away_team="Away FC",
        home_goals=3, away_goals=1, source="source-a",
        retrieved_at_utc=now,
    )
    rejected = ingest_verified_result_observation(
        poll_ledger=polls, binding_registry=bindings, consensus_ledger=ledger,
        provider_id="source-a", provider_fixture_id="provider-fixture-1",
        verified_payload=payload, cutoff_utc=now + timedelta(minutes=1),
        record=mismatched_record, trust_policy=policy(),
    )
    assert rejected.reason_code == "signed_payload_score_record_mismatch"
    assert rejected.observation_receipt is None
    assert len(ledger.history("canonical-fixture-1")) == 1

    forged_identity_record = MatchRecord(
        match_id="canonical-fixture-1", kickoff_utc=KICKOFF,
        competition="Premier Division", home_team="Forged Home FC", away_team="Away FC",
        home_goals=2, away_goals=1, source="source-a",
        retrieved_at_utc=now,
    )
    identity_rejected = ingest_verified_result_observation(
        poll_ledger=polls, binding_registry=bindings, consensus_ledger=ledger,
        provider_id="source-a", provider_fixture_id="provider-fixture-1",
        verified_payload=payload, cutoff_utc=now + timedelta(minutes=1),
        record=forged_identity_record, trust_policy=policy(),
    )
    assert identity_rejected.reason_code == "signed_payload_fixture_identity_record_mismatch"
    assert identity_rejected.observation_receipt is None
    assert len(ledger.history("canonical-fixture-1")) == 1


def test_policy_configuration_is_immutable_within_a_policy_version(tmp_path):
    ledger = ResultRevisionConsensusLedger(tmp_path / "results.sqlite")
    original = policy()
    ledger.append(record("source-a"), original)
    changed = ResultSourceTrustPolicy(
        frozenset({"source-a", "source-b", "source-c"}),
        minimum_independent_sources=3,
        policy_version=original.policy_version,
    )
    with pytest.raises(ValueError, match="without a policy_version increment"):
        ledger.evaluate("canonical-fixture-1", changed)
    with pytest.raises(ValueError, match="without a policy_version increment"):
        ledger.append(record("source-b"), changed)


def test_boolean_normalized_score_is_rejected(tmp_path):
    from dataclasses import replace

    ledger = ResultRevisionConsensusLedger(tmp_path / "results.sqlite")
    forged = replace(record("source-a", home=1), home_goals=True)
    with pytest.raises(ValueError, match="home_goals must be a non-negative integer"):
        ledger.append(forged, policy())


def _ingest_provider_result_for_consensus(
    *, source, home_score, now, polls, bindings, consensus, trust,
    tmp_path, home_team="Home FC",
):
    import hashlib
    import hmac
    import json
    from omegaplus_engine.data.result_evidence import HMACResultEvidenceVerifier
    from omegaplus_engine.data.result_revision_consensus_ledger import ingest_verified_result_observation

    provider_fixture = f"provider-{source}"
    secret = (f"test-secret-for-{source}-must-be-longer-than-32-bytes").encode()
    body = json.dumps({
        "fixture_id": provider_fixture,
        "status": "completed",
        "competition": "Premier Division",
        "home_team": home_team,
        "away_team": "Away FC",
        "kickoff_utc": "2026-12-20T15:00:00Z",
        "score": {"home": home_score, "away": 1},
    }, separators=(",", ":")).encode()
    timestamp = str(int(now.timestamp()))
    signature = hmac.new(secret, timestamp.encode() + b"." + body, hashlib.sha256).hexdigest()
    payload = HMACResultEvidenceVerifier({(source, "key-1"): secret}).verify(
        source_id=source, key_id="key-1", timestamp=timestamp,
        signature_hex=signature, raw_body=body, now=now,
    )
    polls.append(
        provider_id=source, provider_fixture_id=provider_fixture,
        canonical_fixture_id="canonical-fixture-1",
        request_started_at_utc=now - timedelta(seconds=2),
        response_received_at_utc=now,
        ledger_append_started_at_utc=now + timedelta(seconds=1),
        source_endpoint=f"https://{source}.example/results", http_status=200,
        raw_payload=body, result_state="completed",
        provenance={
            "adapter": "integration-test", "schema": "v1",
            "signature_key_id": payload.key_id,
            "signature_timestamp": payload.timestamp,
            "signature_sha256": payload.signature_sha256,
        },
        collection_kind="prospective",
    )
    bindings.review(
        provider_id=source, provider_fixture_id=provider_fixture,
        canonical_fixture_id="canonical-fixture-1", status="active",
        reviewed_by="test-reviewer", reviewed_at_utc=now,
    )
    normalized = MatchRecord(
        match_id="canonical-fixture-1", kickoff_utc=KICKOFF,
        competition="Premier Division", home_team=home_team, away_team="Away FC",
        home_goals=home_score, away_goals=1, source=source,
        retrieved_at_utc=now,
    )
    return ingest_verified_result_observation(
        poll_ledger=polls, binding_registry=bindings,
        consensus_ledger=consensus, provider_id=source,
        provider_fixture_id=provider_fixture, verified_payload=payload,
        cutoff_utc=now + timedelta(seconds=3), record=normalized,
        trust_policy=trust,
    )


def test_two_verified_independent_provider_ingestions_create_consensus(tmp_path):
    from omegaplus_engine.data.result_poll_ledger import ResultPollLedger
    from omegaplus_engine.data.verified_result_binding_gate import ProviderFixtureBindingRegistry
    from omegaplus_engine.data.result_revision_consensus_ledger import ingest_verified_result_observation

    now = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)
    polls = ResultPollLedger(tmp_path / "polls.sqlite")
    bindings = ProviderFixtureBindingRegistry(tmp_path / "bindings.sqlite")
    consensus = ResultRevisionConsensusLedger(tmp_path / "consensus.sqlite")
    trust = policy()
    first = _ingest_provider_result_for_consensus(
        source="source-a", home_score=2, now=now, polls=polls,
        bindings=bindings, consensus=consensus, trust=trust, tmp_path=tmp_path,
    )
    second = _ingest_provider_result_for_consensus(
        source="source-b", home_score=2, now=now + timedelta(minutes=1),
        polls=polls, bindings=bindings, consensus=consensus, trust=trust, tmp_path=tmp_path,
    )
    decision = consensus.evaluate("canonical-fixture-1", trust)
    assert first.reason_code == second.reason_code == "verified_observation_appended"
    assert decision.status == "consensus"
    assert decision.latest_source_ids == ("source-a", "source-b")
    assert decision.score == (2, 1)
    assert decision.research_eligible is False


def test_verified_provider_conflict_and_later_correction_preserve_history(tmp_path):
    from omegaplus_engine.data.result_poll_ledger import ResultPollLedger
    from omegaplus_engine.data.verified_result_binding_gate import ProviderFixtureBindingRegistry

    now = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)
    polls = ResultPollLedger(tmp_path / "polls.sqlite")
    bindings = ProviderFixtureBindingRegistry(tmp_path / "bindings.sqlite")
    consensus = ResultRevisionConsensusLedger(tmp_path / "consensus.sqlite")
    trust = policy()
    _ingest_provider_result_for_consensus(
        source="source-a", home_score=2, now=now, polls=polls,
        bindings=bindings, consensus=consensus, trust=trust, tmp_path=tmp_path,
    )
    _ingest_provider_result_for_consensus(
        source="source-b", home_score=1, now=now + timedelta(minutes=1),
        polls=polls, bindings=bindings, consensus=consensus, trust=trust, tmp_path=tmp_path,
    )
    conflict = consensus.evaluate("canonical-fixture-1", trust)
    correction = _ingest_provider_result_for_consensus(
        source="source-b", home_score=2, now=now + timedelta(minutes=2),
        polls=polls, bindings=bindings, consensus=consensus, trust=trust, tmp_path=tmp_path,
    )
    resolved = consensus.evaluate("canonical-fixture-1", trust)
    assert conflict.reason_code == "score_conflict"
    assert correction.reason_code == "verified_observation_appended"
    assert resolved.status == "consensus"
    assert resolved.score == (2, 1)
    history = consensus.history("canonical-fixture-1")
    assert len(history) == 3
    assert [row["home_goals"] for row in history] == [2, 1, 2]


def test_verified_sources_in_same_independence_group_do_not_create_consensus(tmp_path):
    from omegaplus_engine.data.result_poll_ledger import ResultPollLedger
    from omegaplus_engine.data.verified_result_binding_gate import ProviderFixtureBindingRegistry

    now = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)
    polls = ResultPollLedger(tmp_path / "polls.sqlite")
    bindings = ProviderFixtureBindingRegistry(tmp_path / "bindings.sqlite")
    consensus = ResultRevisionConsensusLedger(tmp_path / "consensus.sqlite")
    trust = policy({
        "source-a": "shared-upstream",
        "source-b": "shared-upstream",
        "source-c": "independent",
    })
    _ingest_provider_result_for_consensus(
        source="source-a", home_score=2, now=now, polls=polls,
        bindings=bindings, consensus=consensus, trust=trust, tmp_path=tmp_path,
    )
    _ingest_provider_result_for_consensus(
        source="source-b", home_score=2, now=now + timedelta(minutes=1),
        polls=polls, bindings=bindings, consensus=consensus, trust=trust, tmp_path=tmp_path,
    )
    decision = consensus.evaluate("canonical-fixture-1", trust)
    assert decision.status == "pending"
    assert decision.reason_code == "insufficient_independent_sources"
    assert decision.research_eligible is False


def test_verified_ingestion_rejects_normalized_retrieval_time_not_in_poll_ledger(tmp_path):
    from omegaplus_engine.data.result_poll_ledger import ResultPollLedger
    from omegaplus_engine.data.verified_result_binding_gate import ProviderFixtureBindingRegistry
    from omegaplus_engine.data.result_revision_consensus_ledger import ingest_verified_result_observation

    now = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)
    polls = ResultPollLedger(tmp_path / "polls.sqlite")
    bindings = ProviderFixtureBindingRegistry(tmp_path / "bindings.sqlite")
    consensus = ResultRevisionConsensusLedger(tmp_path / "consensus.sqlite")
    trust = policy()
    provider_fixture = "provider-source-a"
    secret = b"test-secret-for-source-a-must-be-longer-than-32-bytes"
    body = __import__("json").dumps({
        "fixture_id": provider_fixture,
        "status": "completed",
        "competition": "Premier Division",
        "home_team": "Home FC",
        "away_team": "Away FC",
        "kickoff_utc": "2026-12-20T15:00:00Z",
        "score": {"home": 2, "away": 1},
    }, separators=(",", ":")).encode()
    timestamp = str(int(now.timestamp()))
    signature = hmac.new(secret, timestamp.encode() + b"." + body, hashlib.sha256).hexdigest()
    payload = HMACResultEvidenceVerifier({("source-a", "key-1"): secret}).verify(
        source_id="source-a", key_id="key-1", timestamp=timestamp,
        signature_hex=signature, raw_body=body, now=now,
    )
    polls.append(
        provider_id="source-a", provider_fixture_id=provider_fixture,
        canonical_fixture_id="canonical-fixture-1",
        request_started_at_utc=now - timedelta(seconds=2),
        response_received_at_utc=now,
        ledger_append_started_at_utc=now + timedelta(seconds=1),
        source_endpoint="https://source-a.example/results", http_status=200,
        raw_payload=body, result_state="completed",
        provenance={
            "adapter": "integration-test", "schema": "v1",
            "signature_key_id": payload.key_id,
            "signature_timestamp": payload.timestamp,
            "signature_sha256": payload.signature_sha256,
        },
        collection_kind="prospective",
    )
    bindings.review(
        provider_id="source-a", provider_fixture_id=provider_fixture,
        canonical_fixture_id="canonical-fixture-1", status="active",
        reviewed_by="reviewer", reviewed_at_utc=now,
    )
    forged_time = now + timedelta(days=365)
    normalized = MatchRecord(
        match_id="canonical-fixture-1", kickoff_utc=KICKOFF,
        competition="Premier Division", home_team="Home FC", away_team="Away FC",
        home_goals=2, away_goals=1, source="source-a",
        retrieved_at_utc=forged_time,
    )
    result = ingest_verified_result_observation(
        poll_ledger=polls, binding_registry=bindings, consensus_ledger=consensus,
        provider_id="source-a", provider_fixture_id=provider_fixture,
        verified_payload=payload, cutoff_utc=now + timedelta(minutes=1),
        record=normalized, trust_policy=trust,
    )
    assert result.reason_code == "normalized_retrieval_timestamp_poll_mismatch"
    assert result.observation_receipt is None
    assert consensus.history("canonical-fixture-1") == []


def test_late_arriving_older_source_observation_does_not_supersede_newer_revision(tmp_path):
    ledger = ResultRevisionConsensusLedger(tmp_path / "results.sqlite")
    trust = policy()
    newer_time = KICKOFF + timedelta(hours=5)
    older_time = KICKOFF + timedelta(hours=4)
    ledger.append(record("source-a", home=3, away=1, retrieved=newer_time), trust)
    ledger.append(record("source-a", home=1, away=0, retrieved=older_time), trust)
    ledger.append(record("source-b", home=3, away=1, retrieved=newer_time), trust)

    decision = ledger.evaluate("canonical-fixture-1", trust)

    assert decision.status == "consensus"
    assert decision.score == (3, 1)
    assert decision.reason_code == "independent_sources_agree"


def test_distinct_source_revisions_with_same_latest_timestamp_fail_closed(tmp_path):
    ledger = ResultRevisionConsensusLedger(tmp_path / "results.sqlite")
    trust = policy()
    observed_at = KICKOFF + timedelta(hours=5)
    ledger.append(record("source-a", home=2, away=1, retrieved=observed_at), trust)
    ledger.append(record("source-a", home=3, away=1, retrieved=observed_at), trust)
    ledger.append(record("source-b", home=2, away=1, retrieved=observed_at), trust)

    decision = ledger.evaluate("canonical-fixture-1", trust)

    assert decision.status == "conflict"
    assert decision.reason_code == "source_revision_timestamp_conflict"
    assert decision.score is None
