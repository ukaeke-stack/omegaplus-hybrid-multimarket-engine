from dataclasses import replace
from datetime import datetime, timedelta, timezone

from omegaplus_engine.strategy.provider_replay_protection import ReplayProtectionStore
from omegaplus_engine.strategy.provider_response_trust import (
    ProviderResponseEnvelope, ProviderResponseTrustBoundary,
)


NOW = datetime(2026, 12, 17, 20, 0, tzinfo=timezone.utc)


class FakeAuthenticator:
    def __init__(self, accept=True, error=False):
        self.accept = accept
        self.error = error
        self.calls = 0

    def verify(self, envelope, *, expected_provider_id):
        self.calls += 1
        if self.error:
            raise RuntimeError("fake verifier failure")
        return self.accept and envelope.provider_id == expected_provider_id


def envelope():
    return ProviderResponseEnvelope(
        response_body=b'{"release":"r1"}', signature=b"fake-signature",
        key_id="test-key", request_id="req-1", nonce="nonce-1",
        market_id="over_2_5", provider_id="provider-a",
        issued_at=NOW - timedelta(seconds=1),
        expires_at=NOW + timedelta(seconds=30),
    )


def boundary(authenticator):
    return ProviderResponseTrustBoundary(
        authenticator=authenticator, replay_store=ReplayProtectionStore()
    )


def expected():
    return {
        "expected_request_id": "req-1", "expected_nonce": "nonce-1",
        "expected_market_id": "over_2_5", "expected_provider_id": "provider-a",
        "now": NOW,
    }


def test_accepts_authenticated_context_bound_response_once():
    auth = FakeAuthenticator()
    trust = boundary(auth)
    assert trust.accept(envelope(), **expected()) is True
    assert trust.accept(envelope(), **expected()) is False
    assert auth.calls == 2


def test_missing_authenticator_fails_closed():
    trust = ProviderResponseTrustBoundary(
        authenticator=None, replay_store=ReplayProtectionStore()
    )
    assert trust.accept(envelope(), **expected()) is False


def test_rejects_invalid_signature_before_consuming_challenge():
    auth = FakeAuthenticator(accept=False)
    trust = boundary(auth)
    assert trust.accept(envelope(), **expected()) is False
    auth.accept = True
    assert trust.accept(envelope(), **expected()) is True


def test_verifier_exception_fails_closed_without_consuming_challenge():
    auth = FakeAuthenticator(error=True)
    trust = boundary(auth)
    assert trust.accept(envelope(), **expected()) is False
    auth.error = False
    assert trust.accept(envelope(), **expected()) is True


def test_rejects_wrong_market_provider_nonce_or_request_binding():
    trust = boundary(FakeAuthenticator())
    for changed in (
        replace(envelope(), market_id="draw"),
        replace(envelope(), provider_id="provider-b"),
        replace(envelope(), nonce="other"),
        replace(envelope(), request_id="other"),
    ):
        assert trust.accept(changed, **expected()) is False


def test_rejects_empty_body_signature_or_key_id():
    trust = boundary(FakeAuthenticator())
    for changed in (
        replace(envelope(), response_body=b""),
        replace(envelope(), signature=b""),
        replace(envelope(), key_id=""),
    ):
        assert trust.accept(changed, **expected()) is False


def test_rejects_expired_or_naive_timestamp_after_authentication():
    trust = boundary(FakeAuthenticator())
    expired = replace(envelope(), expires_at=NOW)
    assert trust.accept(expired, **expected()) is False
    naive = replace(envelope(), issued_at=datetime(2026, 12, 17, 19, 59))
    assert trust.accept(naive, **expected()) is False
