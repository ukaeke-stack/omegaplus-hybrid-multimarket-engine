from dataclasses import replace
from datetime import timedelta

from omegaplus_engine.strategy.provider_challenge_registry import SQLiteProviderChallengeRegistry
from omegaplus_engine.strategy.provider_connector import ControlledProviderConnector
from omegaplus_engine.strategy.provider_response_signature import canonical_provider_response

from test_strategy_provider_trust_service import _service, _signed_envelope


def _setup(tmp_path):
    registry = SQLiteProviderChallengeRegistry(str(tmp_path / "challenges.sqlite"))
    service, key, _ = _service(tmp_path, challenge_registry=registry)
    return registry, service, key


def _bind_challenge_signature(key, envelope, request, *, expiry_delta=timedelta(0)):
    bound = replace(
        envelope,
        issued_at=request.issued_at,
        expires_at=request.expires_at + expiry_delta,
        signature=b"pending",
    )
    return replace(bound, signature=key.sign(canonical_provider_response(bound)))


def test_connector_issues_context_and_returns_only_verified_bytes(tmp_path):
    registry, service, key = _setup(tmp_path)

    def transport(request):
        signed = _signed_envelope(key, type("Challenge", (), {
            "request_id": request.request_id, "nonce": request.nonce,
            "market_id": request.market_id, "provider_id": request.provider_id,
            "issued_at": request.issued_at, "expires_at": request.expires_at,
        })())
        return _bind_challenge_signature(key, signed, request)

    connector = ControlledProviderConnector(
        challenge_registry=registry, trust_service=service, transport=transport,
    )
    assert connector.fetch(
        market_id="over_2_5", provider_id="provider-a", body=b'{"query":"fixture"}',
    ) == b'{"status":"ok"}'
    connector.close()
    service.close()


def test_connector_rejects_wrongly_bound_response(tmp_path):
    registry, service, key = _setup(tmp_path)

    def transport(request):
        signed = _signed_envelope(key, type("Challenge", (), {
            "request_id": request.request_id, "nonce": "wrong-nonce",
            "market_id": request.market_id, "provider_id": request.provider_id,
            "issued_at": request.issued_at, "expires_at": request.expires_at,
        })())
        return _bind_challenge_signature(key, signed, request)

    connector = ControlledProviderConnector(
        challenge_registry=registry, trust_service=service, transport=transport,
    )
    assert connector.fetch(
        market_id="over_2_5", provider_id="provider-a", body=b"request",
    ) is None
    connector.close()
    service.close()


def test_connector_rejects_transport_errors_and_untyped_responses(tmp_path):
    registry, service, _ = _setup(tmp_path)

    def broken_transport(_request):
        raise TimeoutError("provider timeout")

    connector = ControlledProviderConnector(
        challenge_registry=registry, trust_service=service, transport=broken_transport,
    )
    assert connector.fetch(
        market_id="draw", provider_id="provider-a", body=b"request",
    ) is None
    connector.close()
    service.close()


def test_connector_requires_durable_challenge_registry(tmp_path):
    service, _, _ = _service(tmp_path)
    registry = SQLiteProviderChallengeRegistry()
    try:
        try:
            ControlledProviderConnector(
                challenge_registry=registry, trust_service=service,
                transport=lambda _request: None,
            )
        except ValueError as exc:
            assert "durable" in str(exc)
        else:
            raise AssertionError("in-memory challenge registry must be rejected")
    finally:
        registry.close()
        service.close()


def test_connector_rejects_provider_selected_challenge_timestamps(tmp_path):
    registry, service, key = _setup(tmp_path)

    def transport(request):
        challenge = type("Challenge", (), {
            "request_id": request.request_id, "nonce": request.nonce,
            "market_id": request.market_id, "provider_id": request.provider_id,
            "issued_at": request.issued_at, "expires_at": request.expires_at,
        })()
        signed = _signed_envelope(key, challenge)
        return _bind_challenge_signature(
            key, signed, request, expiry_delta=timedelta(seconds=30),
        )

    connector = ControlledProviderConnector(
        challenge_registry=registry, trust_service=service, transport=transport,
    )
    assert connector.fetch(
        market_id="over_2_5", provider_id="provider-a", body=b"request",
    ) is None
    connector.close()
    service.close()


def test_connector_rejects_different_challenge_registry(tmp_path):
    registry, service, _ = _setup(tmp_path)
    other = SQLiteProviderChallengeRegistry(str(tmp_path / "other-challenges.sqlite"))
    try:
        try:
            ControlledProviderConnector(
                challenge_registry=other, trust_service=service,
                transport=lambda _request: None,
            )
        except ValueError as exc:
            assert "share" in str(exc)
        else:
            raise AssertionError("connector must share trust service challenge registry")
    finally:
        other.close()
        service.close()
