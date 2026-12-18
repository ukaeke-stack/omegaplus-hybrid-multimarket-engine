# WP48 — Durable provider discovery failure audit

## Implemented

- Persist adapter/query failures in an append-only SQLite table.
- Record only adapter ID, query, sanitized error code, retry/review disposition, and UTC observation time.
- Never persist exception messages, response bodies, request headers, tokens, or credentials.
- Expose chronological failure history for operational diagnosis.
- Enforce update/delete rejection with SQLite triggers.
- Write candidate inserts, successful-source sightings, and failure audit rows in the same batch transaction so an integrity failure rolls back the entire intake batch.

## Operational interpretation

Failure history is diagnostic evidence, not provider-quality evidence. A retry disposition means a later bounded retry may be considered; it does not cause an immediate retry. Authentication and permission failures remain stop-and-review. Repeated failures can inform an operator's decision to disable an adapter, but do not silently change provider authorization.

The local SQLite append-only guarantee does not protect against direct database-file replacement or privileged filesystem access. External centralized audit export and retention policy are not part of this work package.
