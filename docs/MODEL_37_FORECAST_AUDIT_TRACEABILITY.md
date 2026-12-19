# MODEL-37 — Forecast-to-integrity-evidence traceability

## Scope
Persist immutable links from a forecast identifier to an existing MODEL-35
integrity audit event, with optional evaluation/manifest evidence references.

## Guarantees
- A trace cannot be appended unless its integrity audit event already exists.
- Trace records have unique IDs, monotonic sequence numbers and a separate
  SHA-256 hash chain.
- Every load verifies the complete trace chain and fails closed on tampering.
- SQLite triggers reject ordinary UPDATE and DELETE operations.
- Appends use a transaction and return the verified trace history.

## Non-effects and limitations
- This is evidence linkage only: it does not modify forecast values, scores,
  evaluation outcomes, model status, provider permissions, or deployment state.
- It does not assert that a forecast is correct or that referenced evidence is
  authentic; it preserves identifiers for independent review.
- SQLite triggers are not a tamper-proof archive against database/file owners.
  Access control, independent backups, signed external checkpoints and key
  management remain outside this adapter.
