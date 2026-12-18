# MODEL-41 — Settlement and audit cross-store verification

## Purpose

Hash-chain verification alone proves the integrity of the audit entries relative
to one another. It does not prove that every persisted shadow settlement has a
matching audit event, or that the settlement payload still matches its recorded
fingerprint. This read-only verifier closes that gap for the verified settlement
path.

## Checks

`ShadowForecastLedger.verify_verified_settlement_integrity()`:

- verifies and reconstructs the complete settlement audit hash chain;
- checks the persisted sequence and event-ID columns against the chain;
- recalculates each settlement payload fingerprint;
- checks payload identity against the settlement table primary key;
- requires exactly one corresponding verified-settlement audit event;
- checks the audit event's fixture and settlement-fingerprint references;
- detects orphan audit events and settlements without audit evidence.

The result is a deterministic report with validity, row counts, matched count,
audit head hash and stable issue codes. It does not repair, rewrite, settle or
delete records.

## Limits

The verifier detects inconsistency; it does not make SQLite tamper-proof. An
operator with database-file access can bypass triggers or replace the file.
Independent backups and externally retained signed checkpoints remain separate
operational controls.

No provider permissions, model promotion, deployment or wagering are changed.
