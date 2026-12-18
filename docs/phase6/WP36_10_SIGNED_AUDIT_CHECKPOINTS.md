# WP36.10 — Detached signed audit checkpoints

## Implemented

- Added Ed25519 detached checkpoints over a domain-separated canonical payload containing the audit sequence, current event hash, signer ID, and timezone-aware creation timestamp.
- Checkpoint creation first verifies the SQLite audit hash chain and refuses to sign an invalid chain.
- Verification checks the Ed25519 signature, key length, checkpoint shape, minimum sequence, and monotonic progression relative to a previously retained checkpoint.
- Same-sequence/same-head checkpoints are accepted as idempotent snapshots; a lower sequence, changed head at the same sequence, or signer change is rejected.
- Private signing material is passed by the caller and is never stored by the evidence database.

## Operational requirement

The signed checkpoint must be exported and retained independently (for example, in a separately administered immutable object store or offline archive). Keeping it only beside the SQLite database does not protect against a privileged attacker who can replace both. The current implementation creates and verifies checkpoint objects; it does not provision keys, schedule exports, contact remote storage, or implement key rotation for checkpoint signers.

## Trust registry boundary

Provider-evidence Ed25519 verification continues to persist the exact trust-registry version used in its verification audit event. HMAC result evidence uses separately configured source/key material and does not claim a provider trust-registry version. Settlement traceability still requires production callers to configure both raw-evidence persistence and the settlement verifier; this work does not silently enable those integrations.

## Verification status

Focused tests were added for empty-chain anchoring, signature/key tampering, monotonic sequence checks, invalid-chain refusal, and naive timestamp rejection. They are included in the WP36 CI job. Do not treat this as verified until GitHub Actions runs on the resulting branch head.
