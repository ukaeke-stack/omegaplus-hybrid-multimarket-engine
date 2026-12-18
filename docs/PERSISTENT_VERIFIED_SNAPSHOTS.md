# Persistent verified dataset snapshots

This module stores a previously validated `VerifiedDatasetSnapshot` as one
JSON artifact containing canonical rows and a provenance manifest.

## Safety properties

- The writer rechecks the canonical content digest and requires an explicit,
  non-empty approval-reference identifier for every source.
- The artifact is written to a temporary file, flushed and fsynced, then
  installed with an atomic create-only hard link. Existing artifacts are never
  overwritten. Temporary files are removed after success or failure.
- The loader reconstructs typed canonical rows and verifies artifact version,
  row count, source set, approval-reference coverage and canonical SHA-256.
- The manifest retains schema version, creation time, reconciliation reference
  and source set, and the caller's approval-document/version references.

## Limitations

Approval references are provenance pointers, not legal determinations. This
writer does not independently re-check a live source registry or licence terms;
the upstream verified-snapshot builder must remain the only supported creation
path. SHA-256 detects accidental or unsophisticated modification when the
expected digest is retained, but the artifact is not digitally signed and is
not WORM storage. Atomic hard-link installation requires a filesystem that
supports hard links; unsupported filesystems fail closed. Concurrent writers
cannot replace an existing artifact, but no multi-host locking or immutable
object-store policy is provided.

This phase does not connect model-fitting entry points, fit models, or deploy
models. No providers are enabled and no acquisition/training is performed.
