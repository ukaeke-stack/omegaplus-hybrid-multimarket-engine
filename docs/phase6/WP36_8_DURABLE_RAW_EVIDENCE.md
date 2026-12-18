# WP36.8 — Durable Raw Evidence and Quarantine

## Delivered scope

`SQLiteRawEvidenceStore` adds durable SQLite storage for approved-contract ingestion inspection results.

- Persists exact response bytes, SHA-256 digest, source ID, request correlation ID, retrieval timestamp, and allow-listed response headers.
- Persists declared publication/kickoff values with precision, chronology decision, and deterministic quarantine reason.
- Excludes authorization and cookie headers because capture uses a strict header allow-list.
- Verifies the body digest on read and provides a whole-store integrity check.
- Rejects ordinary UPDATE and DELETE operations using SQLite immutability triggers.
- Treats repeated source/request-correlation pairs with identical bytes as idempotent replays and returns the original evidence ID.
- Rejects reuse of a source/request-correlation pair with different response bytes.

## Atomicity and replay semantics

The capture boundary assigns a fresh evidence ID on each capture. Replay identity is based on the unique source/request-correlation pair and the response digest. A repeated pair with identical bytes is returned as an exact replay; a repeated pair with different bytes is rejected. The raw body and quarantine decision are committed in one transaction.

Quarantine listing returns metadata only. Raw bytes are retrieved by an exact evidence ID.

## Limits

- SQLite triggers do not protect against a privileged actor replacing the database or rewriting its schema.
- SHA-256 detects corruption but is not a signature or external tamper-proof anchor.
- The store is not yet wired into a production ingestion worker, remote object store, off-host audit checkpoint, or settlement evidence reference.
- No provider is connected; tests use synthetic data only.
- No live wagering or bookmaker execution is enabled.

## Verification

The test module covers restart persistence, exact byte preservation, header redaction, replay idempotency, conflicting request-ID reuse, quarantine persistence, immutability, and digest corruption detection. It has not yet been executed in CI on this branch.