from datetime import datetime, timezone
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


def add_evidence(store, source, *, score=(2, 1), status="finished"):
    payload = {
        "fixture_id": "provider-fixture-1", "status": status,
        "home_score": score[0], "away_score": score[1],
    }
    body = json.dumps(payload, separators=(",", ":")).encode()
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


def test_rejects_alias_sources_from_same_independence_group(tmp_path):
    service, stores, ids, ledger, audit = setup(tmp_path, same_group=True)
    try:
        with pytest.raises(ValueError, match="not independent"):
            service.settle("over_2_5", "candidate-1",
                           {source: row.evidence_id for source, row in ids.items()})
        assert ledger.calls == []
    finally:
        close(stores, audit)


def test_rejects_missing_source_or_duplicate_evidence_id(tmp_path):
    service, stores, ids, ledger, audit = setup(tmp_path)
    try:
        with pytest.raises(ValueError, match="independent result sources"):
            service.settle("over_2_5", "candidate-1",
                           {"provider-a": ids["provider-a"].evidence_id})
        with pytest.raises(ValueError, match="cannot be reused"):
            service.settle("over_2_5", "candidate-1", {
                "provider-a": ids["provider-a"].evidence_id,
                "provider-b": ids["provider-a"].evidence_id,
            })
        assert ledger.calls == []
    finally:
        close(stores, audit)


def test_rejects_tampered_or_non_finished_evidence_before_settlement(tmp_path):
    service, stores, ids, ledger, audit = setup(tmp_path)
    try:
        row = ids["provider-b"]
        stores["provider-b"]._db.execute(
            "UPDATE result_evidence SET raw_body=? WHERE evidence_id=?",
            (b'{"status":"finished"}', row.evidence_id),
        )
    except Exception:
        # The evidence store's append-only trigger correctly blocks mutation.
        pass
    try:
        with pytest.raises((PermissionError, ValueError)):
            service.settle("over_2_5", "candidate-1",
                           {source: row.evidence_id for source, row in ids.items()})
        assert ledger.calls == []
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
