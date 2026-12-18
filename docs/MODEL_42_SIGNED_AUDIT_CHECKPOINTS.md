# MODEL-42 — Externally signed audit checkpoints

## Scope

Defines a canonical detached checkpoint containing a ledger identifier, sequence,
hash-chain head, UTC issuance time, signature algorithm and key identifier.
The signature covers every checkpoint field except the signature itself.
Verification checks both the injected signature verifier and that the checkpoint
is an exact prefix anchor of a locally valid audit chain.

## Key custody and operations

Signing is injected through a callback so the private key can remain in an
independently controlled KMS/HSM or signing service. The SQLite database must
not store the private signing key. Retain exported checkpoint envelopes outside
the database and preferably outside the application host's administrative
boundary. Verify them during backup audits and recovery exercises.

Production must configure an explicitly approved algorithm and key identifier,
rotation/revocation policy, signer authorization, immutable/off-host retention,
and independent monitoring. The repository does not select a production key,
call a KMS, transmit checkpoints, or schedule exports.

## Limits

Tests use a test-only signer; they do not establish production cryptographic
strength or key custody. A valid signature proves the checkpoint was signed by
the configured key, not that source data was true or providers were independent.
This feature does not provide automatic backup, replication, key management,
timestamp authority, deployment, model promotion or wagering.
