# API Contract Automation

The proposed v1 API is represented in `openapi/omegaplus-v1.yaml` (OpenAPI 3.0.3).
It remains a draft and is not an authorization to implement or expose a production endpoint.

## Automated checks

- OpenAPI structural validation via `openapi-spec-validator`.
- Consumer request validation, including rejection of engine-owned prediction fields.
- Provider response-fixture validation for fixtures, forecast results, abstentions, market lifecycle/availability and error envelopes.
- Bounds checks for probability values.

Run locally:

```bash
python -m pip install "pytest>=8" "PyYAML>=6" "jsonschema>=4.20" "openapi-spec-validator>=0.7"
openapi-spec-validator openapi/omegaplus-v1.yaml
pytest tests/test_api_contracts.py
```

The provider checks currently validate synthetic response fixtures against the published schemas.
They do not exercise an HTTP provider implementation: no API routes, provider adapter, authentication
implementation, persistence, worker, or live prediction service exists. Add HTTP-level provider
verification and consumer-driven broker/pact verification only after a provider implementation and
its deployment/test environment exist.

## Approval gate

The document remains **Draft for engineering review**. Product and engine owners must still approve
lifecycle mapping, authentication/token decisions, query semantics, probability completeness/tolerance,
abstention semantics, idempotency behaviour, and immutable-record version fields. No market is
promoted and no production service is enabled by this change.
