from dataclasses import replace
from datetime import datetime, timezone
import hashlib
import hmac

import pytest

from omegaplus_engine.data.result_evidence import HMACResultEvidenceVerifier
from omegaplus_engine.data.result_evidence_store import ImmutableResultEvidenceStore
from omegaplus_engine.data.result_normalization import (
    AuthenticatedResultNormalizer,
    CanonicalFixtureIdentity,
    ProviderResultFieldMap,
)

UTC = timezone.utc
NOW = datetime(2026, 12, 16, 15, 0, tzinfo=UTC)
KICKOFF = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
SECRET = b"provider-signing-secret-material-32-bytes-minimum"
OTHER_SECRET = b"another-provider-signing-secret-material-32-bytes"


def stored_evidence(tmp_path, payload, source="provider-a"):
    body = payload if isinstance(payload, bytes) else __import__("json").dumps(payload).encode()
    stamp = str(int(NOW.timestamp()))
    secret = SECRET if source == "provider-a" else OTHER_SECRET
    signature = hmac.new(secret, stamp.encode() + b"." + body, hashlib.sha256).hexdigest()
    verified = HMACResultEvidenceVerifier({(source, "key-1"): secret}).verify(
        source_id=source, key_id="key-1", timestamp=stamp,
        signature_hex=signature, raw_body=body, now=NOW,
    )
    store = ImmutableResultEvidenceStore(tmp_path / f"{source}.sqlite")
    return store, store.persist(verified, inserted_at_utc=NOW)


def configured_normalizer(**kwargs):
    verifier = HMACResultEvidenceVerifier({("provider-a", "key-1"): SECRET, ("provider-b", "key-1"): OTHER_SECRET})
    return AuthenticatedResultNormalizer(fixture_map(), verifier=verifier, **kwargs)


def fixture_map():
    identity = CanonicalFixtureIdentity(
        provider_fixture_id="provider-fixture-91",
        match_id="canonical-match-001",
        kickoff_utc=KICKOFF,
        competition="Reviewed Premier Division",
        home_team="Home FC",
        away_team="Away FC",
    )
    return {identity.provider_fixture_id: identity}


def test_normalizes_only_finished_result_using_reviewed_fixture_identity(tmp_path):
    store, row = stored_evidence(tmp_path, {
        "fixture_id": "provider-fixture-91", "status": "finished",
        "home_score": 2, "away_score": 1,
        "home_team": "Untrusted Home Name", "competition": "Untrusted Competition",
    })
    try:
        record = configured_normalizer().normalize(row)
        assert record.match_id == "canonical-match-001"
        assert record.competition == "Reviewed Premier Division"
        assert record.home_team == "Home FC"
        assert record.away_team == "Away FC"
        assert (record.home_goals, record.away_goals) == (2, 1)
        assert record.source == "provider-a"
        assert record.retrieved_at_utc == NOW
        assert record.over_2_5 is True
    finally:
        store.close()


@pytest.mark.parametrize("status", ["scheduled", "live", "postponed", "abandoned", ""])
def test_rejects_non_finished_status(tmp_path, status):
    store, row = stored_evidence(tmp_path, {
        "fixture_id": "provider-fixture-91", "status": status,
        "home_score": 2, "away_score": 1,
    })
    try:
        with pytest.raises(ValueError, match="not explicitly marked finished"):
            configured_normalizer().normalize(row)
    finally:
        store.close()


def test_rejects_unmapped_fixture_and_invalid_score_types(tmp_path):
    store, row = stored_evidence(tmp_path, {
        "fixture_id": "unknown-fixture", "status": "finished",
        "home_score": 2, "away_score": 1,
    })
    try:
        with pytest.raises(ValueError, match="no reviewed canonical mapping"):
            configured_normalizer().normalize(row)
    finally:
        store.close()

    store, row = stored_evidence(tmp_path, {
        "fixture_id": "provider-fixture-91", "status": "finished",
        "home_score": True, "away_score": 1,
    }, source="provider-b")
    try:
        with pytest.raises(ValueError, match="non-negative integer"):
            AuthenticatedResultNormalizer(fixture_map()).normalize(row)
    finally:
        store.close()


def test_supports_explicit_provider_field_mapping(tmp_path):
    store, row = stored_evidence(tmp_path, {
        "id": "provider-fixture-91", "state": "complete",
        "home": 3, "away": 2,
    })
    fields = ProviderResultFieldMap(
        fixture_id="id", status="state", home_score="home", away_score="away"
    )
    try:
        record = configured_normalizer(fields=fields, finished_status="complete").normalize(row)
        assert (record.home_goals, record.away_goals) == (3, 2)
    finally:
        store.close()


def test_rejects_duplicate_json_keys_and_evidence_before_kickoff(tmp_path):
    with pytest.raises(ValueError, match="duplicate JSON"):
        stored_evidence(
            tmp_path,
            b'{"fixture_id":"provider-fixture-91","fixture_id":"provider-fixture-91",'
            b'"status":"finished","home_score":1,"away_score":0}',
        )

    store, row = stored_evidence(tmp_path, {
        "fixture_id": "provider-fixture-91", "status": "finished",
        "home_score": 1, "away_score": 0,
    })
    original = fixture_map()["provider-fixture-91"]
    late_identity = replace(original, kickoff_utc=NOW.replace(hour=16))
    late_map = {"provider-fixture-91": late_identity}
    verifier = HMACResultEvidenceVerifier({("provider-a", "key-1"): SECRET})
    try:
        with pytest.raises(ValueError, match="predates"):
            AuthenticatedResultNormalizer(late_map, verifier=verifier).normalize(row)
    finally:
        store.close()


def test_field_map_rejects_duplicate_keys():
    with pytest.raises(ValueError, match="distinct"):
        ProviderResultFieldMap(fixture_id="same", status="same",
                               home_score="home", away_score="away")



def test_rejects_tampered_body_signature_timestamp_source_and_key(tmp_path):
    store, row = stored_evidence(tmp_path, {
        "fixture_id": "provider-fixture-91", "status": "finished",
        "home_score": 1, "away_score": 0,
    })
    normalizer = configured_normalizer()
    try:
        variants = [
            replace(row, raw_body=row.raw_body + b" "),
            replace(row, signature_hex="0" * 64),
            replace(row, timestamp_header=str(int(NOW.timestamp()) - 1)),
            replace(row, source_id="provider-b"),
            replace(row, key_id="unknown-key"),
        ]
        for tampered in variants:
            with pytest.raises((PermissionError, ValueError)):
                normalizer.normalize(tampered)
    finally:
        store.close()


def test_legacy_evidence_without_signature_material_fails_closed(tmp_path):
    store, row = stored_evidence(tmp_path, {
        "fixture_id": "provider-fixture-91", "status": "finished",
        "home_score": 1, "away_score": 0,
    })
    try:
        with pytest.raises(PermissionError, match="lacks original signature inputs"):
            configured_normalizer().normalize(
                replace(row, timestamp_header=None, signature_hex=None)
            )
    finally:
        store.close()


def test_requires_explicit_verifier_configuration():
    with pytest.raises(TypeError):
        AuthenticatedResultNormalizer(fixture_map())
