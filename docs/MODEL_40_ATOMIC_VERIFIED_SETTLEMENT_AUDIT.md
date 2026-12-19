# MODEL-40 — Atomic verified settlement and audit

## Scope

The verified shadow-results bridge now writes a settlement row and its integrity
audit event in one SQLite transaction owned by `ShadowForecastLedger`. The
settlement is committed only if the matching audit event is also appended.

The audit uses the existing `AuditEvent` / `IntegrityAuditLedger` hash-chain
contract and a dedicated table in the same database file/connection as shadow
settlements. Its event records the fixture ID, consensus fingerprint, source
IDs, policy version and settlement fingerprint.

## Retry and failure behavior

- An identical retry reuses the settlement only if its corresponding audit
  event is present and exactly matches the expected event.
- Conflicting settlement content is rejected.
- A settlement without its corresponding audit event fails closed.
- Audit insert errors roll back the settlement insert because both writes are
  inside the same `BEGIN IMMEDIATE` transaction.
- Audit loads reconstruct and verify the complete hash chain; malformed or
  tampered entries fail closed.
- SQLite triggers reject ordinary update/delete operations.

## Limits

This provides atomicity within one SQLite database transaction, not a
cryptographically tamper-proof archive. A database owner can alter the file,
drop triggers, or replace the database. External signed checkpoints, controlled
filesystem access, backup/restore procedures and independent audit export are
still operational requirements. The source trust policy remains an explicit
operator allowlist; this change does not authenticate provider ownership or
transport.

No forecast is changed, no model is promoted or deployed, and no wager is
placed.
