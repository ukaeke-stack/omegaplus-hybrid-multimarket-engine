# WP43.49 — Observation-ledger migration serialization

## Change

The observation ledger previously inspected legacy SQLite schemas and applied
missing columns without taking a write lock around the complete inspection and
migration sequence. Two workers starting against the same legacy database
could both observe a missing column and race the same `ALTER TABLE`.

The constructor now:

1. Applies the idempotent base schema.
2. Starts `BEGIN IMMEDIATE` before inspecting legacy columns.
3. Rechecks the schema while holding SQLite's write reservation.
4. Applies only missing columns.
5. Commits the migration as one transaction, or rolls it back on error.

SQLite connections use a 30-second busy timeout so concurrent startup waits for
the migration owner rather than failing immediately on transient lock contention.

## Regression coverage

A new test creates a legacy database missing the lease and provenance columns,
then starts eight independent ledger constructors concurrently. It asserts
that all constructors complete and that every required migration column exists.

## Limits

This is same-host SQLite migration serialization. It does not make SQLite a
multi-host coordination service, provide distributed transactions, or establish
provider conformance. No provider ingestion, training execution, deployment,
or wagering is activated by this change.
