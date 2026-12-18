# WP43.45 — Atomic provider challenge consumption

## Finding

WP43.44 checked issued challenge provenance in the managed trust service, but the response replay marker was written to a separate SQLite database. Signature verification and challenge consumption therefore crossed independent persistence boundaries. A crash or storage failure could leave the issued challenge apparently live even after another store recorded consumption, or vice versa.

## Correction

- Added a nullable `consumed_at` field to the durable provider challenge table, with an in-place migration for existing databases.
- Added `SQLiteProviderChallengeRegistry.consume`, which starts an immediate SQLite transaction and conditionally marks the exact request ID, nonce, market, provider, issue time and expiry as consumed.
- The conditional update succeeds only once, only for the exact persisted challenge, and only before expiry. A mismatch or competing consumption rolls back.
- Challenge resolution now rejects previously consumed challenges.
- The managed provider trust service still authenticates the complete signed response first, then uses the challenge registry's atomic consumer. This puts the one-time state transition in the same database that owns the issued challenge.
- Added tests for identity mismatch, one-time consumption, restart persistence, and rejection of a previously accepted signed response after service restart.

## Scope and limitations

This removes the split-database atomicity gap for the managed provider-response path. The separate replay store remains available for standalone trust-boundary use and is retained in the service's existing construction/ownership contract; the managed service's challenge consumption is performed by the challenge registry. This is local SQLite atomicity, not multi-host coordination or a distributed transaction. Real provider transport, protected key custody, provider-side signing, production service registration and deployment remain unconfigured. No ingestion or production deployment is activated.
