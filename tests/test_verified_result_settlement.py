from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json

import pytest

from omegaplus_engine.data.result_evidence import HMACResultEvidenceVerifier
from omegaplus_engine.data.result_evidence_store import ImmutableResultEvidenceStore
from omegaplus_engine.data.result_normalization import (
    AuthenticatedResultNormalizer, CanonicalFixtureIdentity,
)
from omegaplus_engine.data.results_verification import ResultSourceTrustPolicy
from omegaplus_engine.strategy.contracts import StrategyCandidate
from omegaplus_engine.strategy.shadow import ShadowForecastLedger
from omegaplus_engine.data.verified_result_settlement import (
    VerifiedResultSettlementService, VerifiedSettlementAuditStore,
)

UTC = timezone.utc
NOW = datetime(2026, 12, 16, 15, 0, tzinfo=UTC)
KICKOFF = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
SOURCES = ("provider-a", "provider-b")
SECRETS = {
    "provider-a": b"provider-a-signing-secret-material-32-bytes",
    "provider-b": b"provider-b-signing-secret-material-32-bytes",
}


class FakeLedger:
    def __init__(self):
        self.calls = []

    def settle_from_match_record(self, market_id, candidate_id, match):
        self.calls.append((market_id, candidate_id, match))
        return {"status": "settlement_recorded", "settlement_fingerprint": "sha256:" + "a" * 64}


class FakeBatchLedger(FakeLedger):
    def __init__(self, forecasts):
        super().__init__()
        self.forecasts = forecasts

    def list_forecasts(self, market_id, candidate_id):
        return self.forecasts

    def list_settlements(self, market_id, candidate_id):
        return []


def add_evidence(store, source, *, score=(2, 1), status="finished", pretty=False):
    payload = {
        "fixture_id": "provider-fixture-1", "status": status,
        "home_score": score[0], "away_score": score[1],
    }
    body = json.dumps(payload, indent=2 if pretty else None,
                      separators=None if pretty else (",", ":")).encode()
    timestamp = str(int(NOW.timestamp()))
    signature = hmac.new(
        SECRETS[source], timestamp.encode("ascii") + b"." + body, hashlib.sha256
    ).hexdigest()
    verifier = HMACResultEvidenceVerifier({(source, "key-1"): SECRETS[source]})
    verified = verifier.verify(
        source_id=source, key_id="key-1", timestamp=timestamp,
        signature_hex=signature, raw_body=body, now=NOW,
    )
    return store.persist(verified, inserted_at_utc=NOW)


def setup(tmp_path, *, same_group=False):
    stores, normalizers, ids = {}, {}, {}
    identity = CanonicalFixtureIdentity(
        provider_fixture_id="provider-fixture-1", match_id="canonical-1",
        kickoff_utc=KICKOFF, competition="Reviewed League",
        home_team="Home FC", away_team="Away FC",
    )
    for source in SOURCES:
        store = ImmutableResultEvidenceStore(tmp_path / f"{source}.sqlite")
        ids[source] = add_evidence(store, source)
        stores[source] = store
        verifier = HMACResultEvidenceVerifier({(source, "key-1"): SECRETS[source]})
        normalizers[source] = AuthenticatedResultNormalizer(
            {identity.provider_fixture_id: identity}, verifier=verifier
        )
    groups = {
        "provider-a": "upstream-x",
        "provider-b": "upstream-x" if same_group else "upstream-y",
    }
    policy = ResultSourceTrustPolicy(
        frozenset(SOURCES), source_independence_groups=groups,
    )
    ledger, audit = FakeLedger(), VerifiedSettlementAuditStore(tmp_path / "audit.sqlite")
    service = VerifiedResultSettlementService(
        evidence_stores=stores, normalizers=normalizers,
        trust_policy=policy, settlement_ledger=ledger, audit_store=audit,
    )
    return service, stores, ids, ledger, audit


def close(stores, audit):
    for store in stores.values():
        store.close()
    audit.close()


def test_settlement_requires_reverified_independent_evidence_and_records_provenance(tmp_path):
    service, stores, ids, ledger, audit = setup(tmp_path)
    try:
        result = service.settle(
            "over_2_5", "candidate-1",
            {source: row.evidence_id for source, row in ids.items()},
        )
        assert result["status"] == "settlement_recorded"
        assert result["outcome"] is True
        assert result["source_ids"] == SOURCES
        events = audit.list_events(result["audit_event_key"])
        assert [event["event_type"] for event in events] == [
            "settlement_authorized", "settlement_recorded",
        ]
        payload = json.loads(events[-1]["payload_json"])
        assert payload["consensus_fingerprint"] == result["consensus_fingerprint"]
        assert payload["policy_version"] == "result-source-trust-v1"
        assert len(payload["evidence"]) == 2
        assert len(ledger.calls) == 1
    finally:
        close(stores, audit)


def test_rejects_trust_policy_with_too_few_independent_groups():
    with pytest.raises(ValueError, match="independent group count"):
        ResultSourceTrustPolicy(
            frozenset(SOURCES),
            source_independence_groups={
                "provider-a": "same-upstream",
                "provider-b": "same-upstream",
            },
        )


def test_rejects_missing_source_or_duplicate_evidence_id(tmp_path):
    service, stores, ids, ledger, audit = setup(tmp_path)
    try:
        with pytest.raises(ValueError, match="independent result sources"):
            service.settle("over_2_5", "candidate-1",
                           {"provider-a": ids["provider-a"].evidence_id})
        assert ledger.calls == []
    finally:
        close(stores, audit)


def test_rejects_tampered_or_non_finished_evidence_before_settlement(tmp_path):
    service, stores, ids, ledger, audit = setup(tmp_path)
    row = ids["provider-b"]
    stores["provider-b"]._db.execute("DROP TRIGGER result_evidence_no_update")
    stores["provider-b"]._db.execute(
        "UPDATE result_evidence SET raw_body=? WHERE evidence_id=?",
        (b'{"status":"finished"}', row.evidence_id),
    )
    try:
        with pytest.raises((PermissionError, ValueError)):
            service.settle("over_2_5", "candidate-1",
                           {source: row.evidence_id for source, row in ids.items()})
        assert ledger.calls == []
    finally:
        close(stores, audit)



def strategy_candidate(half_life=90):
    return StrategyCandidate(
        market_id="over_2_5",
        strategy_family="poisson_decay",
        parameters={"half_life_days": half_life, "prior_strength": 8},
        code_version="git:verified-settlement-test",
        hypothesis=f"Verified settlement integration test {half_life}.",
    )


def test_service_settles_real_shadow_ledger_only_after_consensus(tmp_path):
    stores, normalizers, ids = {}, {}, {}
    identity = CanonicalFixtureIdentity(
        provider_fixture_id="provider-fixture-1", match_id="canonical-1",
        kickoff_utc=KICKOFF, competition="Reviewed League",
        home_team="Home FC", away_team="Away FC",
    )
    for source in SOURCES:
        store = ImmutableResultEvidenceStore(tmp_path / f"real-{source}.sqlite")
        ids[source] = add_evidence(store, source)
        stores[source] = store
        verifier = HMACResultEvidenceVerifier({(source, "key-1"): SECRETS[source]})
        normalizers[source] = AuthenticatedResultNormalizer(
            {identity.provider_fixture_id: identity}, verifier=verifier
        )
    policy = ResultSourceTrustPolicy(
        frozenset(SOURCES),
        source_independence_groups={"provider-a": "upstream-a", "provider-b": "upstream-b"},
    )
    ledger = ShadowForecastLedger(tmp_path / "shadow.sqlite")
    candidate, benchmark = strategy_candidate(), strategy_candidate(180)
    ledger.record_paired_forecast(
        candidate, benchmark, match_id="canonical-1",
        competition="Reviewed League", home_team="Home FC", away_team="Away FC",
        kickoff_utc=KICKOFF, forecast_at_utc=KICKOFF - timedelta(hours=1),
        candidate_frozen_at_utc=KICKOFF - timedelta(hours=2),
        research_dataset_fingerprint="sha256:" + "b" * 64,
        candidate_probability=0.72, benchmark_probability=0.61,
    )
    audit = VerifiedSettlementAuditStore(tmp_path / "real-audit.sqlite")
    service = VerifiedResultSettlementService(
        evidence_stores=stores, normalizers=normalizers, trust_policy=policy,
        settlement_ledger=ledger, audit_store=audit,
    )
    try:
        batch = service.settle_available(candidate.market_id, candidate.candidate_id)
        assert batch["pending_count"] == 1
        assert batch["skipped"] == []
        assert len(batch["settled"]) == 1
        result = batch["settled"][0]
        assert result["status"] == "settlement_recorded"
        assert result["match_id"] == "canonical-1"
        evidence = ledger.build_evidence(
            candidate.market_id, candidate.candidate_id, benchmark_id=benchmark.candidate_id
        )
        assert evidence["evidence"].settled_count == 1
        assert evidence["evidence"].forecast_count == 1
        events = audit.list_events(result["audit_event_key"])
        assert len(events) == 2
    finally:
        ledger.close()
        close(stores, audit)


def test_rejects_source_store_aliasing_before_consensus(tmp_path):
    service, stores, ids, ledger, audit = setup(tmp_path)
    aliased = VerifiedResultSettlementService(
        evidence_stores={
            "provider-a": stores["provider-a"],
            "provider-b": stores["provider-a"],
        },
        normalizers=service.normalizers,
        trust_policy=service.trust_policy,
        settlement_ledger=ledger,
        audit_store=audit,
    )
    try:
        with pytest.raises(PermissionError, match="source identity"):
            aliased.settle("over_2_5", "candidate-1", {
                "provider-a": ids["provider-a"].evidence_id,
                "provider-b": ids["provider-a"].evidence_id,
            })
        assert ledger.calls == []
    finally:
        close(stores, audit)


def test_rejects_disagreeing_authenticated_scores_before_settlement(tmp_path):
    service, stores, ids, ledger, audit = setup(tmp_path)
    try:
        conflicting = add_evidence(stores["provider-b"], "provider-b", score=(1, 0))
        with pytest.raises(ValueError, match="disagree on full-time score"):
            service.settle("over_2_5", "candidate-1", {
                "provider-a": ids["provider-a"].evidence_id,
                "provider-b": conflicting.evidence_id,
            })
        assert ledger.calls == []
    finally:
        close(stores, audit)


def test_batch_settlement_skips_multiple_rows_from_one_source(tmp_path):
    service, stores, ids, original_ledger, audit = setup(tmp_path)
    add_evidence(stores["provider-a"], "provider-a", pretty=True)
    batch_ledger = FakeBatchLedger([{"match_id": "canonical-1"}])
    service.settlement_ledger = batch_ledger
    try:
        result = service.settle_available("over_2_5", "candidate-1")
        assert result["pending_count"] == 1
        assert result["settled"] == []
        assert result["skipped"] == [{
            "match_id": "canonical-1",
            "reason": "ambiguous_multiple_evidence_rows_for_source",
            "source_ids": ["provider-a"],
        }]
        assert batch_ledger.calls == []
    finally:
        close(stores, audit)

def test_audit_store_rejects_conflicting_event_replay(tmp_path):
    audit = VerifiedSettlementAuditStore(tmp_path / "audit.sqlite")
    try:
        audit.append("event-1", "settlement_authorized", {"a": 1})
        with pytest.raises(ValueError, match="conflicting replay"):
            audit.append("event-1", "settlement_authorized", {"a": 2})
    finally:
        audit.close()


def test_tenant_bound_settlement_worker_writes_only_its_account_database(tmp_path):
    from omegaplus_engine.data.tenant_storage import TenantStorageRouter

    evidence_root = tmp_path / "evidence"\n    evidence_root.mkdir()\n    template, stores, ids, template_ledger, template_audit = setup(evidence_root)
    router = TenantStorageRouter(tmp_path / "tenant-results")
    candidate, benchmark = strategy_candidate(), strategy_candidate(180)
    try:
        tenant = router.open_account("account-a")
        tenant.ledger.record_paired_forecast(
            candidate, benchmark, match_id="canonical-1",
            competition="Reviewed League", home_team="Home FC", away_team="Away FC",
            kickoff_utc=KICKOFF, forecast_at_utc=KICKOFF - timedelta(hours=1),
            candidate_frozen_at_utc=KICKOFF - timedelta(hours=2),
            research_dataset_fingerprint="sha256:" + "c" * 64,
            candidate_probability=0.72, benchmark_probability=0.61,
        )
        worker = router.create_verified_settlement_service(
            "account-a", evidence_stores=stores, normalizers=template.normalizers,
            trust_policy=template.trust_policy,
        )
        assert worker.settlement_ledger is tenant.ledger
        assert worker.audit_store is tenant.audit_store
        result = worker.settle_available(candidate.market_id, candidate.candidate_id)
        assert result["pending_count"] == 1
        assert len(result["settled"]) == 1
        other = router.open_account("account-b")
        assert other.ledger.list_forecasts(candidate.market_id, candidate.candidate_id) == []
        assert other.audit_store.list_settlement_records() == ()
        assert len(tenant.audit_store.list_settlement_records()) == 1
    finally:
        router.close()
        close(stores, template_audit)
