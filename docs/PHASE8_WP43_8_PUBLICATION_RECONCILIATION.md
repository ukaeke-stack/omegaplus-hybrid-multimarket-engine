# WP43.8 — publication receipt/outbox consistency reconciliation

## Implementation

- Both persistence primitives now support read-only lookup by the shared
  idempotency key.
- `reconcile_publication` compares receipt and outbox presence, payload
  equality, and lifecycle compatibility.
- Findings use stable codes: `receipt_missing`, `outbox_item_missing`,
  `payload_shape_invalid`, `payload_mismatch`, and
  `lifecycle_state_mismatch`.
- Compatible states are prepared with pending/leased, submitted with delivered,
  and failed with dead_letter.
- The reconciler is read-only. It never creates, deletes, retries, acknowledges,
  or repairs either record.

## Consistency model and limitations

The receipt store and outbox still use independent SQLite transactions. This
reconciler detects divergence after the fact; it does not provide atomic commit
across both stores, distributed transactions, automatic repair, or exactly-once
external delivery. A missing record or lifecycle mismatch requires controlled
operator investigation and publisher-side reconciliation before any retry.

This is not production integration. Authentication, database durability and
backup/restore, concurrency policy across processes, retention, monitoring,
alerting, and real publisher reconciliation remain outstanding. No production
database, credentials, deployment, betting execution, or user data is touched.
