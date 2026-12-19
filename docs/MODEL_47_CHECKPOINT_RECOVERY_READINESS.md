# MODEL-47 — Fail-closed checkpoint recovery readiness

## Purpose

MODEL-47 adds a single recovery-readiness assessment over the signed checkpoint
archive, the local audit ledger, and an independently retained expected-latest
checkpoint. It combines the MODEL-43 series verifier and MODEL-46 expected-anchor
check, then adds a stricter recovery condition: the expected checkpoint must
cover the complete current ledger head, not merely an older valid prefix.

## Readiness conditions

`verify_checkpoint_recovery(...)` reports `ready=True` only when:

- the local audit ledger verifies;
- every checkpoint in the supplied archive is valid and ordered;
- the independently retained expected checkpoint is present as the latest
  archive item and its signature verifies;
- the expected checkpoint sequence equals the current ledger entry count; and
- the expected checkpoint head hash equals the current ledger head hash.

Stable issue codes from the underlying verifiers are retained. Additional
recovery-specific issue codes identify a stale expected sequence or mismatched
head hash. The report is immutable and deterministic for the supplied inputs.

## Operational boundary

This is an evidence check, not a restore procedure. It does not download or
upload archives, fetch an independent anchor, repair a ledger, roll back data,
change provider permissions, promote or deploy a model, or place wagers. The
caller remains responsible for obtaining the expected checkpoint from a
separately administered retention boundary and for performing controlled
restore drills against isolated copies.

Tests use a deliberately non-production test signer. They do not validate
production cryptography, KMS/HSM integration, remote retention, access control,
backup completeness, or disaster-recovery time objectives. A recovery-ready
report is necessary evidence for a controlled drill, not proof that the whole
production service can be restored.
