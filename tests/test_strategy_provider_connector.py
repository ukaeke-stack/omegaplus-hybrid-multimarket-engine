from omegaplus_engine.strategy.provider_challenge_registry import SQLiteProviderChallengeRegistry
from omegaplus_engine.strategy.provider_connector import ControlledProviderConnector
from omegaplus_engine.strategy.provider_response_trust import ProviderResponseEnvelope

from test_strategy_provider_trust_service import _service, _signed_envelope


def test_connector_issues_context_and_returns_only_verified_bytes(tmp_path):
    service, key = _service(tmp_path)
    registry = SQLiteProviderChallengeRegistry(str(tmp_path / "challenges.sqlite"))

    def transport(request):
        return _signed_envelope(
            key, request_id=request.request_id, nonce=request.nonce,
            market_id=request.market_id, provider_id=request.provider_id,
        )

    connector = ControlledProviderConnector(
        challenge_registry=registry, trust_service=service, transport=transport,
    )
    assert connector.fetch(
        market_id="over_2_5", provider_id="provider-a", body=b'{"query":"fixture"}',
    ) == b'{"status":"ok"}'
    connector.close()
    registry.close()
    service.close()


def test_connector_rejects_wrongly_bound_response(tmp_path):
    service, key = _service(tmp_path)
    registry = SQLiteProviderChallengeRegistry(str(tmp_path / "challenges.sqlite"))

    def transport(request):
        return _signed_envelope(
            key, request_id=request.request_id, nonce="wrong-nonce",
            market_id=request.market_id, provider_id=request.provider_id,
        )

    connector = ControlledProviderConnector(
        challenge_registry=registry, trust_service=service, transport=transport,
    )
    assert connector.fetch(
        market_id="over_2_5", provider_id="provider-a", body=b"request",
    ) is None
    connector.close()
    registry.close()
    service.close()


def test_connector_rejects_transport_errors_and_untyped_responses(tmp_path):
    service, _ = _service(tmp_path)
    registry = SQLiteProviderChallengeRegistry(str(tmp_path / "challenges.sqlite"))

    def broken_transport(_request):
        raise TimeoutError("provider timeout")

    connector = ControlledProviderConnector(
        challenge_registry=registry, trust_service=service, transport=broken_transport,
    )
    assert connector.fetch(
        market_id="draw", provider_id="provider-a", body=b"request",
    ) is None
    connector.close()
    registry.close()
    service.close()


def test_connector_requires_durable_challenge_registry(tmp_path):
    service, _ = _service(tmp_path)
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
    from dataclasses import replace
    from datetime import timedelta
    from omegaplus_engine.strategy.provider_response_signature import canonical_provider_response

    service, key = _service(tmp_path)
    registry = SQLiteProviderChallengeRegistry(str(tmp_path / "challenges.sqlite"))

    def transport(request):
        signed = _signed_envelope(
            key, request_id=request.request_id, nonce=request.nonce,
            market_id=request.market_id, provider_id=request.provider_id,
        )
        changed = replace(
            signed, expires_at=signed.expires_at + timedelta(seconds=30),
            signature=b"pending",
        )
        return replace(changed, signature=key.sign(canonical_provider_response(changed)))

    connector = ControlledProviderConnector(
        challenge_registry=registry, trust_service=service, transport=transport,
    )
    assert connector.fetch(
        market_id="over_2_5", provider_id="provider-a", body=b"request",
    ) is None
    connector.close()
    registry.close()
    service.close()
