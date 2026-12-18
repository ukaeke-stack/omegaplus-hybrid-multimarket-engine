# WP36.12 — Independent checkpoint archive contract

## Implemented

- Added a `CheckpointArchive` protocol for caller-supplied append-only retention systems.
- Added a test-only in-memory archive that verifies Ed25519 signatures and rejects sequence rollback, conflicting same-sequence heads, duplicate-head advancement, and signer changes.
- Added store-to-archive verification. It checks the local hash chain, validates every retained checkpoint signature and progression, enforces an expected signer identity, and compares the current local head with the latest retained anchor.
- Verification distinguishes a matching head, missing anchor, invalid archive, invalid local chain, database rollback, uncheckpointed local events, and same-sequence hash mismatch.

## Security boundary and limitations

The in-memory implementation is a test fixture, not durable storage and not an independent security boundary. No remote object store, WORM service, external signer, scheduled checkpoint export, signer rotation protocol, or production integration is configured. A production deployment must supply an archive administered independently from the evidence database, retain checkpoint records outside the database failure domain, protect the public-key/signer mapping, and run verification during startup and before settlement/audit acceptance.

A local database that is ahead of the latest retained checkpoint is reported as `store_ahead_of_anchor`; it is not treated as tampering or as fully anchored. Operators must create and independently retain a new signed checkpoint before treating the newer head as externally anchored. Signer rotation intentionally fails closed until a separately reviewed rotation protocol is implemented.

## Verification status

Tests are included in the focused WP36 workflow. No test result is claimed until GitHub Actions runs against the resulting commit.
