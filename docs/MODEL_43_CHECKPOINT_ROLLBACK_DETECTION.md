# MODEL-43 — Checkpoint history and rollback detection

Extends MODEL-42 with read-only verification of an ordered series of signed
checkpoint envelopes against a locally valid audit ledger. The verifier rejects
non-increasing checkpoint sequence numbers, timestamp regression, invalid
signatures, unknown ledger identity, and anchors that do not match the exact
ledger prefix hash.

A valid series provides evidence that retained anchors are internally ordered
and still resolve to the current chain. It cannot prove that an operator has
not omitted the newest checkpoint unless the verifier obtains the expected
latest checkpoint from an independent retention boundary or trusted monitor.
Timestamps are signed claims, not a trusted timestamp authority.

This module does not store or transmit checkpoints, contact a KMS/HSM, manage
keys, establish external timestamping, or deploy monitoring. Production must
retain checkpoint envelopes outside the database and preferably outside the
application host's administrative boundary.
