from datetime import datetime, timezone
import base64
import hashlib
import json

import pytest

from omegaplus_engine.data.api_football import ApiFootballClient, ApiFootballResponseEvidence
from omegaplus_engine.data.api_football_attestation import sign_api_football_capture
from omegaplus_engine.data.result_evidence import HMACResultEvidenceVerifier


UTC = timezone.utc
SECRET = b"omegaplus-internal-attestation-test-key-32-bytes"


class _FakeResponse:
    def __init__(self, raw, status=200):
        self._raw = raw
        self.status = status
        self.headers = {"content-type": "application/json"}

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return self._raw


def _evidence(status=200, raw=None):
    if raw is None:
        raw = json.dumps({"errors": [], "response": [{"fixture": {"id": 123}}]}).encode()
    client = ApiFootballClient(
        api_key="test-key", max_retries=0,
        opener=lambda request, timeout: _FakeResponse(raw, status),
        clock=lambda: datetime(2026, 12, 19, 10, 0, tzinfo=UTC),
    )
    _, evidence = client._get_json_with_evidence("fixtures", {"date": "2026-12-19"})
    return evidence


def test_attestation_binds_exact_capture_metadata_and_raw_bytes():
    evidence = _evidence()
    signed = sign_api_football_capture(
        evidence, key_id="internal-key-1", secret=SECRET,
        issued_at_utc=datetime(2026, 12, 19, 10, 1, tzinfo=UTC),
    )
    verified = HMACResultEvidenceVerifier({("api-football", "internal-key-1"): SECRET}).verify(
        source_id=signed.source_id, key_id=signed.key_id, timestamp=signed.timestamp,
        signature_hex=signed.signature_hex, raw_body=signed.raw_body,
        now=datetime(2026, 12, 19, 10, 1, tzinfo=UTC),
    )
    envelope = json.loads(verified.raw_body)
    assert envelope["attestation_schema"] == "omegaplus.api-football.capture.v1"
    assert envelope["source_id"] == "api-football"
    assert envelope["request_correlation_id"] == "correlation-123"
    assert envelope["http_status"] == 200
    assert envelope["response_sha256"] == evidence.sha256
    assert base64.b64decode(envelope["response_body_base64"]) == evidence.raw_body


def test_attestation_rejects_non_success_http_status():
    with pytest.raises(ValueError, match="HTTP 200"):
        sign_api_football_capture(_evidence(204), key_id="key", secret=SECRET)


def test_attestation_rejects_capture_digest_mismatch():
    evidence = _evidence()
    tampered = ApiFootballResponseEvidence(
        request_url=evidence.request_url, request_correlation_id=evidence.request_correlation_id,
        status_code=evidence.status_code, retrieved_at_utc=evidence.retrieved_at_utc,
        raw_body=evidence.raw_body + b"tampered", sha256=evidence.sha256,
        response_headers=evidence.response_headers,
    )
    with pytest.raises(ValueError, match="issued unchanged by the API-Football client"):
        sign_api_football_capture(tampered, key_id="key", secret=SECRET)


def test_attestation_rejects_short_internal_secret():
    with pytest.raises(ValueError, match="32 bytes"):
        sign_api_football_capture(_evidence(), key_id="key", secret=b"short")


def test_capture_attestation_verifies_into_account_final_result():
    from omegaplus_engine.data.ingest import MatchRecord
    from omegaplus_engine.strategy.account_final_result_evidence import AccountAuthenticatedFinalResult

    kickoff = datetime(2026, 12, 18, 18, 0, tzinfo=UTC)
    response = {
        "errors": [],
        "response": [{
            "fixture": {"id": 123, "date": kickoff.isoformat(), "status": {"short": "FT"}},
            "league": {"name": "Test League"},
            "teams": {"home": {"name": "Home"}, "away": {"name": "Away"}},
            "goals": {"home": 2, "away": 1},
        }],
    }
    raw = json.dumps(response, separators=(",", ":")).encode()
    evidence = _evidence(raw=raw)
    signed = sign_api_football_capture(
        evidence, key_id="internal-key-1", secret=SECRET,
        issued_at_utc=datetime(2026, 12, 19, 10, 1, tzinfo=UTC),
    )
    verified = HMACResultEvidenceVerifier({("api-football", "internal-key-1"): SECRET}).verify(
        source_id=signed.source_id, key_id=signed.key_id, timestamp=signed.timestamp,
        signature_hex=signed.signature_hex, raw_body=signed.raw_body,
        now=datetime(2026, 12, 19, 10, 1, tzinfo=UTC),
    )
    record = MatchRecord(
        match_id="api-football:123", kickoff_utc=kickoff, competition="Test League",
        home_team="Home", away_team="Away", home_goals=2, away_goals=1,
        source="api-football", retrieved_at_utc=evidence.retrieved_at_utc,
    )
    result = AccountAuthenticatedFinalResult(
        canonical_match_id="api-football:123", competition="Test League",
        home_team="Home", away_team="Away", kickoff_utc=kickoff, final_status="FT",
        match_record=record, provider_payload=verified,
    )
    assert result.match_record.home_goals == 2
    assert verified.sha256 == hashlib.sha256(signed.raw_body).hexdigest()


def test_capture_attestation_rejects_tampered_embedded_response_even_with_recomputed_digest():
    from dataclasses import replace
    from omegaplus_engine.data.ingest import MatchRecord
    from omegaplus_engine.strategy.account_final_result_evidence import AccountAuthenticatedFinalResult

    signed = sign_api_football_capture(
        _evidence(), key_id="internal-key-1", secret=SECRET,
        issued_at_utc=datetime(2026, 12, 19, 10, 1, tzinfo=UTC),
    )
    verified = HMACResultEvidenceVerifier({("api-football", "internal-key-1"): SECRET}).verify(
        source_id=signed.source_id, key_id=signed.key_id, timestamp=signed.timestamp,
        signature_hex=signed.signature_hex, raw_body=signed.raw_body,
        now=datetime(2026, 12, 19, 10, 1, tzinfo=UTC),
    )
    record = MatchRecord(
        match_id="api-football:123", kickoff_utc=datetime(2026, 12, 18, 18, 0, tzinfo=UTC),
        competition="Test League", home_team="Home", away_team="Away",
        home_goals=2, away_goals=1, source="api-football",
        retrieved_at_utc=datetime(2026, 12, 19, 10, 0, tzinfo=UTC),
    )
    with pytest.raises(PermissionError, match="signed provider payload"):
        AccountAuthenticatedFinalResult(
            canonical_match_id="api-football:123", competition="Test League",
            home_team="Home", away_team="Away", kickoff_utc=record.kickoff_utc,
            final_status="FT", match_record=record, provider_payload=verified,
        )


def test_attestation_strips_query_and_fragment_from_signed_request_url():
    from dataclasses import replace
    evidence = replace(_evidence(), request_url="https://v3.football.api-sports.io/fixtures?token=private-secret&account_id=private-account#private-fragment")
    signed = sign_api_football_capture(evidence, key_id="internal-key-1", secret=SECRET,
                                       issued_at_utc=datetime(2026, 12, 19, 10, 1, tzinfo=UTC))
    verified = HMACResultEvidenceVerifier({("api-football", "internal-key-1"): SECRET}).verify(
        source_id=signed.source_id, key_id=signed.key_id, timestamp=signed.timestamp,
        signature_hex=signed.signature_hex, raw_body=signed.raw_body,
        now=datetime(2026, 12, 19, 10, 1, tzinfo=UTC),
    )
    envelope = json.loads(verified.raw_body)
    assert envelope["request_url"] == "https://v3.football.api-sports.io/fixtures"
    assert "private-secret" not in verified.raw_body.decode()
    assert "private-account" not in verified.raw_body.decode()
    assert "private-fragment" not in verified.raw_body.decode()


def test_attestation_rejects_url_embedded_credentials():
    from dataclasses import replace
    evidence = replace(_evidence(), request_url="https://user:password@v3.football.api-sports.io/fixtures")
    with pytest.raises(ValueError, match="issued unchanged by the API-Football client"):
        sign_api_football_capture(evidence, key_id="internal-key-1", secret=SECRET)


def test_attestation_rejects_modified_embedded_response_even_if_inner_digest_is_recomputed():
    signed = sign_api_football_capture(
        _evidence(), key_id="internal-key-1", secret=SECRET,
        issued_at_utc=datetime(2026, 12, 19, 10, 1, tzinfo=UTC),
    )
    envelope = json.loads(signed.raw_body)
    original = base64.b64decode(envelope["response_body_base64"])
    modified = original.replace(b"123", b"999", 1)
    assert modified != original
    envelope["response_body_base64"] = base64.b64encode(modified).decode("ascii")
    envelope["response_sha256"] = hashlib.sha256(modified).hexdigest()
    tampered_body = json.dumps(envelope, sort_keys=True, separators=(",", ":")).encode()
    verifier = HMACResultEvidenceVerifier({("api-football", "internal-key-1"): SECRET})
    with pytest.raises(PermissionError, match="signature verification failed"):
        verifier.verify(
            source_id=signed.source_id, key_id=signed.key_id, timestamp=signed.timestamp,
            signature_hex=signed.signature_hex, raw_body=tampered_body,
            now=datetime(2026, 12, 19, 10, 1, tzinfo=UTC),
        )


@pytest.mark.parametrize(
    "request_url",
    [
        "https://attacker.example/fixtures",
        "https://v3.football.api-sports.io:8443/fixtures",
        "https://v3.football.api-sports.io/not-fixtures",
    ],
)
def test_attestation_rejects_noncanonical_api_football_endpoints(request_url):
    from dataclasses import replace

    evidence = replace(_evidence(), request_url=request_url)
    with pytest.raises(ValueError, match="issued unchanged by the API-Football client"):
        sign_api_football_capture(evidence, key_id="internal-key-1", secret=SECRET)


def test_attestation_rejects_missing_capture_correlation_id():
    from dataclasses import replace

    evidence = replace(_evidence(), request_correlation_id=" ")
    with pytest.raises(ValueError, match="issued unchanged by the API-Football client"):
        sign_api_football_capture(evidence, key_id="internal-key-1", secret=SECRET)


def test_attestation_rejects_naive_capture_retrieval_timestamp():
    from dataclasses import replace

    evidence = replace(_evidence(), retrieved_at_utc=datetime(2026, 12, 19, 10, 0))
    with pytest.raises(ValueError, match="issued unchanged by the API-Football client"):
        sign_api_football_capture(evidence, key_id="internal-key-1", secret=SECRET)


def test_attestation_rejects_issue_time_before_response_retrieval():
    evidence = _evidence()
    with pytest.raises(ValueError, match="cannot precede response retrieval"):
        sign_api_football_capture(
            evidence, key_id="internal-key-1", secret=SECRET,
            issued_at_utc=datetime(2026, 12, 19, 9, 59, tzinfo=UTC),
        )


def test_attestation_rejects_manually_constructed_capture_evidence():
    evidence = _evidence()
    forged = ApiFootballResponseEvidence(
        request_url=evidence.request_url, request_correlation_id=evidence.request_correlation_id,
        status_code=evidence.status_code, retrieved_at_utc=evidence.retrieved_at_utc,
        raw_body=evidence.raw_body, sha256=evidence.sha256,
        response_headers=evidence.response_headers,
    )
    with pytest.raises(PermissionError, match="issued unchanged by the API-Football client"):
        sign_api_football_capture(forged, key_id="internal-key-1", secret=SECRET,
                                 issued_at_utc=datetime(2026, 12, 19, 10, 1, tzinfo=UTC))


def test_attestation_rejects_modified_client_capture_even_if_digest_is_recomputed():
    from dataclasses import replace
    evidence = _evidence()
    altered = evidence.raw_body + b" forged"
    forged = replace(evidence, raw_body=altered, sha256=hashlib.sha256(altered).hexdigest())
    with pytest.raises(PermissionError, match="issued unchanged by the API-Football client"):
        sign_api_football_capture(forged, key_id="internal-key-1", secret=SECRET,
                                 issued_at_utc=datetime(2026, 12, 19, 10, 1, tzinfo=UTC))
