# WP63 — Portable external audit checkpoint export

## Scope
WP63 exports a human-reviewed WP62 checkpoint as a deterministic, portable
JSON-compatible envelope. The envelope includes checkpoint identity, reviewer,
reason, timestamp, and per-ledger row counts and SHA-256 digests.

## Workflow
1. A human creates and verifies a local checkpoint.
2. Export the checkpoint envelope.
3. Store the complete envelope or its digest in a separately controlled system
   (for example, a signed release record, immutable object store, or independent
   compliance archive).
4. Later, retrieve that external copy and verify its envelope digest before
   comparing the checkpointed ledger prefixes locally.

The export contains metadata and hashes only, not source event payloads,
provider credentials, or fetched documents. Export is deterministic for a
given checkpoint. Verification detects accidental or unauthorized changes to
the exported envelope.

## Security limitations
The envelope SHA-256 digest is an integrity checksum, not an identity signature.
Anyone who can rewrite the envelope can recompute the digest. It does not prove
reviewer identity, trusted time, or external custody. Those properties require
an independently controlled signing key and external storage/anchoring process.
The code deliberately does not invent or embed signing keys or call external
services.

## Safety
No provider polling, approval, retry dispatch, model activation, deployment,
or wagering is performed. Export and verification do not mutate source ledgers.

## Validation
Tests cover deterministic export, digest verification, payload tampering,
unexpected fields, and invalid checkpoint identifiers.
