# WP43.41 — Managed provider-trust service boundary

## Implemented

- Added `ManagedProviderTrustService` as the application-facing boundary for provider trust.
- Service construction is backed by `load_managed_provider_trust_runtime` and the explicit protected deployment configuration.
- Provider response verification creates an Ed25519 verifier from the latest durable provider-trust snapshot on every request; callers cannot inject signing-key maps or snapshots.
- Trust updates pass only through the managed signed-update runtime and its pinned signing-root identity.
- Audit health is checked before verification/update and checked again after verification before an acceptance is returned. Closed or unhealthy service instances fail closed.
- Added tests for managed-snapshot response verification, provider binding, and closed-service rejection.

## Boundary and limitations

This is an in-process service boundary, not yet a network API, provider connector, dependency-injection registration, or deployed service. The repository audit found no existing production provider-trust update call site to migrate. No real provider keys, production trust configuration, secret manager, hardware-backed key custody, cross-host consistency, or deployment credentials have been provisioned by this change.

The current trust runtime uses separate SQLite databases for provider keys and signing roots. The provider trust update and its audit event are transactionally coupled in the provider database; signing-root persistence is separate. The service does not claim a distributed transaction across those stores.

The service authenticates provider response signatures only. Request challenge binding, expiry, and replay consumption remain the responsibility of the existing `ProviderResponseTrustBoundary`; this service does not silently bypass or replace that boundary.

## Activation status

Code integration only. Production provider ingestion remains disabled until deployment configuration, durable storage, operational key custody, service registration, and end-to-end provider integration are independently provisioned and verified. No wagering, bookmaker account access, or movement of funds is implemented.
