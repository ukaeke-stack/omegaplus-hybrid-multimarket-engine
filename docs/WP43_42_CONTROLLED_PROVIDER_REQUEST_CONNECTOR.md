# WP43.42 — Controlled provider request connector

## Scope

This work composes the durable challenge registry and managed provider-trust service into one request lifecycle. It does not introduce a provider-specific network client or enable live ingestion.

## Request lifecycle

1. Accept an explicit market ID, provider ID, and non-empty request body.
2. Issue a short-lived request ID and nonce through the durable challenge registry.
3. Pass an immutable request object to an injected transport callable. The transport owns provider-specific HTTPS, authentication, timeouts, and response decoding.
4. Require the returned object to be a ProviderResponseEnvelope.
5. Resolve the issued challenge from the registry and check its request/market/provider binding and expiry.
6. Pass the exact stored request ID and nonce plus market/provider identity to ManagedProviderTrustService.verify_provider_response.
7. Return response bytes only after signature, context, expiry, audit-health, and durable replay checks succeed. Transport, lookup, type, and verification failures return None.

## Security properties

- A caller cannot choose or override the request ID or nonce.
- The connector requires a durable challenge registry; in-memory registries are rejected.
- The trust service remains responsible for managed key resolution, signed-envelope verification, and durable one-time replay consumption.
- The challenge registry and replay database remain separate SQLite stores. This is not a distributed transaction.
- The connector does not log payloads, signatures, nonces, or provider credentials.
- Transport implementation and real provider conformance remain external integration requirements.

## Not enabled

This is a library-level controlled boundary. No provider URL, credential, network transport, production service registration, or deployment secret is configured by this change. Live provider ingestion remains disabled until a provider-specific transport and deployment configuration are reviewed and tested end-to-end.
