# MODEL-36 — Durable integrity audit persistence

## Scope
Add an opt-in SQLite persistence adapter for the MODEL-35 audit ledger. The
existing immutable ledger remains the canonical hash-chain contract.

## Guarantees
- Appends execute under SQLite `BEGIN IMMEDIATE`, serializing concurrent writers.
- Event IDs and sequence numbers are unique; duplicate IDs fail closed.
- Every load reconstructs and validates the full existing hash chain.
- Database triggers reject ordinary SQL UPDATE and DELETE operations on entries.
- A failed insert rolls back without leaving a partial append.
- No source registry, provider permission, reconciliation result, forecast,
  model promotion or deployment state is modified.

## Boundaries
SQLite triggers are not a tamper-proof archive: a database owner can alter the
schema or file, and filesystem/database administrators can replace the file.
Use restricted filesystem permissions, encrypted storage where required,
independent backups, and external signed checkpoints for stronger guarantees.
This adapter does not provide access control, key management, signatures,
remote replication, or automatic incident-to-forecast mutation.

## Validation
Tests cover persistence/reload, duplicate rejection, update/delete guards,
tamper detection, timeout validation and concurrent append serialization.
