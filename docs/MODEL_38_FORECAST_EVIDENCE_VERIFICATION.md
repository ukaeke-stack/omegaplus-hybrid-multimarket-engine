# MODEL-38 — Cross-store forecast evidence verification

## Scope

Add a read-only verification operation that checks both the MODEL-35 integrity
audit chain and MODEL-37 forecast trace chain, then confirms every forecast
trace references an event in the verified audit ledger.

## Verification behavior

- Both stores must point to the same SQLite database.
- Each store loads and verifies its complete hash chain.
- Every trace's `audit_event_id` must exist in the verified audit ledger.
- Missing cross-store references produce an explicit failed verification
  result and a sorted list of unresolved event IDs.
- Malformed or tampered chains and storage errors fail closed by raising; they
  are not converted into a successful or partial result.
- Verification is read-only and does not repair or rewrite records.

## Non-effects and limitations

This checks internal chain integrity and referential consistency only. It does
not establish that source data or evidence is authentic, that a forecast is
accurate, or that a model is eligible for promotion. It does not alter provider
permissions, forecast values, model status, deployment, or wagering.

SQLite triggers and hashes are defense-in-depth, not a tamper-proof archive
against a database or filesystem administrator. Independent backups, signed
external checkpoints, access controls, and key management remain separate
operational requirements.
