# WP62 — Human-anchored provider audit integrity

## Scope
WP62 adds a read-only verifier and an explicitly human-attributed checkpoint
for the provider discovery, failure, identity, evidence, retry, lease, and
provider-review append-only ledgers.

## Operation
- A reviewer creates a checkpoint with a non-empty identity and reason.
- The checkpoint stores deterministic SHA-256 digests and row counts for each
  covered ledger, using stable primary-key order and canonical JSON encoding.
- Verification compares the checkpointed row prefix, not just the current
  row count. It distinguishes unchanged rows, new rows since checkpoint,
  missing rows, and content mismatches.
- New legitimate events are reported as `new_events`, not as tampering.
  A reviewer can inspect them and create a later checkpoint.
- A missing checkpoint is reported as `unanchored`; legacy history is never
  silently rewritten or retroactively declared verified.

## Threat model and limitations
This detects edits, deletions, and reordering of checkpointed rows when the
checkpoint remains intact. Existing SQLite append-only triggers remain useful
but are not a security boundary against a database owner or privileged attacker.
A local attacker able to rewrite both source ledgers and checkpoint history can
recompute hashes. This is not a digital signature, remote timestamp, WORM store,
or externally anchored transparency log. Stronger protection requires exporting
checkpoint digests to an independently controlled system and signing/anchoring
them there.

The verifier performs no network access, provider polling, approval, retry
dispatch, model activation, deployment, or wagering. Hashes cover canonical
ledger records only; no credentials or fetched response bodies are introduced.

## Validation
Tests cover unanchored state, clean verification, post-checkpoint additions,
trigger-bypassing row alteration, row deletion, and human attribution checks.
