# MODEL-19 — Persistent pre-registration audit ledger

The SQLite ledger stores each complete pre-registration plan, its plan fingerprint,
a ledger-generated UTC registration timestamp, a sequence number, the previous
record hash, and a hash of the complete record.

- Writers use BEGIN IMMEDIATE to serialize concurrent appends.
- Plan IDs are unique.
- UPDATE and DELETE triggers reject ordinary record edits.
- Verification recomputes the plan fingerprint and every record hash, checks
  sequence continuity, hash linkage, monotonic timestamps, and registration
  strictly before the declared holdout start.
- Caller-supplied registration timestamps remain part of the plan protocol but
  are not treated as the ledger's independent registration timestamp.

## Security boundary

This is tamper-evident, not tamper-proof. A database owner can remove triggers,
rewrite the database, and recompute the chain. Stronger auditability requires
restricted write access, off-host immutable backups, and an independently
trusted timestamp or signed checkpoint. It cannot prove the holdout was never
inspected, establish source licensing, or authorize evaluation or promotion.

Tests use a controlled clock to validate mechanics only. They are not football
performance evidence.


## MODEL-18 contract enforcement

The ledger accepts only the complete, canonical MODEL-18 plan schema. It
reconstructs the plan through the MODEL-18 factory and compares the normalized
payload and fingerprint before registration and during verification. A
self-consistent hash over an incomplete or extended arbitrary mapping is not
accepted as a valid pre-registration plan.


## In-memory operation

The ledger supports `PreregistrationLedger(":memory:")` using a unique named
SQLite shared-cache URI and a retained anchor connection. This keeps the same
in-memory database available across the ledger's short-lived operation
connections. Each ledger instance receives an isolated database. Call
`close()` (or use the ledger as a context manager) to release the anchor;
operations after close raise `RuntimeError`. In-memory ledgers are ephemeral
and are not a substitute for a durable audit database.
