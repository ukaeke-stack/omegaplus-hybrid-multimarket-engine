# WP43.41 — Managed provider-trust service boundary

## Implemented

- Added `ManagedProviderTrustService` as the application-facing boundary for provider trust.
- Service construction is backed by `load_managed_provider_trust_runtime` and explicit protected deployment configuration, plus a separately provisioned durable SQLite replay database.
- Provider response verification builds an Ed25519 authenticator from the latest durable provider-trust snapshot for each request.
- Every acceptance passes through `ProviderResponseTrustBoundary`: expected request ID, nonce, market, and provider must match; the signed envelope is authenticated; and its challenge is atomically consumed in durable replay storage.
- Repeated response submissions are rejected. Wrong request context is rejected before replay consumption.
- Trust updates pass only through the managed signed-update runtime and its pinned signing-root identity.
- Audit health is checked before and after verification/update. Closed or unhealthy service instances fail closed.
- Tests cover valid managed verification, replay rejection, wrong-context rejection without consuming the valid challenge, and closed-service rejection.

## Boundary and limitations

This is an in-process service boundary, not yet a network API, provider connector, dependency-injection registration, or deployed service. The repository audit found no existing production provider-trust update call site to migrate. No real provider keys, production trust configuration, secret manager, hardware-backed key custody, cross-host consistency, or deployment credentials have been provisioned.

The service expects the caller to supply the exact challenge context issued for the outbound provider request. The challenge issuance/lookup registry and outbound provider client still need to be composed into a single provider connector so callers cannot fabricate expected context. Replay storage is a separate durable SQLite database; it is not transactionally coupled to provider trust or signing-root storage.

The current trust runtime uses separate SQLite databases for provider keys and signing roots. The provider trust update and its audit event are transactionally coupled in the provider database; signing-root persistence is separate. The service does not claim a distributed transaction across these stores.

## Activation status

Code integration only. Production provider ingestion remains disabled until challenge issuance, provider connector wiring, deployment configuration, durable storage, operational key custody, service registration, and end-to-end provider integration are independently provisioned and verified. No wagering, bookmaker account access, or movement of funds is implemented.
