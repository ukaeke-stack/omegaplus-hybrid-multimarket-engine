# MODEL-42 — Independent forecast-evidence checkpoints

## Scope

MODEL-42 adds a SQLite checkpoint registry intended to live in a database file
separate from the live audit and forecast-trace stores. It accepts only reports
that pass MODEL-40 strict validation, stores the report and its digest, and
links checkpoint records in a sequence-checked SHA-256 chain.

## Write behavior

- Checkpoint IDs are unique.
- Repeating an ID with the same report digest is idempotent.
- Reusing an ID with a different report digest fails.
- Each append is serialized with SQLite `BEGIN IMMEDIATE`.
- The registry verifies the existing chain before accepting another record.
- Ordinary SQL updates and deletes are rejected by triggers.

## Verification and limits

Loading revalidates every embedded report, digest reference, sequence number,
previous-hash link and checkpoint hash. Corruption fails closed.

The registry is logically separate only when the caller supplies a genuinely
separate database file and protects it with independent access controls and
backups. SQLite triggers and a local hash chain do not protect against an
operator who can rewrite the database, drop triggers, or replace both the
registry and its backups. The recorded timestamp is supplied by the host clock
and is not a trusted timestamp. This is not a digital signature, external
witness, or independently hosted tamper-proof archive.

The module does not modify forecasts, results, provider permissions, model
promotion, deployment, or wagering.
