# WP43.44 — Enforce issued-challenge provenance at the trust service boundary

## Finding

The controlled connector resolved a challenge and compared the response's identity and timestamps before calling the managed trust service. However, the trust service itself accepted caller-supplied expected request context without consulting the durable challenge registry. Another application call site could therefore bypass the connector and submit a correctly signed response against fabricated context, subject only to the replay store's lifetime and uniqueness checks.

## Correction

- The managed trust service now requires a durable `SQLiteProviderChallengeRegistry`.
- Before signature verification or replay consumption, the service independently resolves the request ID, market and provider from that registry.
- It requires the caller's nonce and every signed response identity/timestamp field to match the persisted challenge exactly.
- The service owns and closes its challenge registry alongside its replay store and managed trust runtime.
- The protected configuration factory now requires an explicit durable challenge database path distinct from replay storage.
- The connector must share the exact registry instance used by the trust service; construction fails closed if it does not.
- Regression tests cover fabricated request context, provider-selected timestamps, non-durable registry configuration, and connector/service registry mismatch.

## Scope and limitations

This removes the trust service's reliance on caller assertions for challenge provenance. Challenge and replay consumption still occur in separate SQLite databases and are not a distributed atomic transaction. Local durable SQLite is not multi-host coordination. Real provider transport, provider credentials, protected key custody, service registration, and production deployment remain unconfigured. This work does not activate ingestion or deployment.
