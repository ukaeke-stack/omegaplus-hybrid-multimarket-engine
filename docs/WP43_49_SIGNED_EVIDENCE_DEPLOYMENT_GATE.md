# WP43.49 — Signed evidence deployment gate

## Change
- Add `SignedEvidenceDeploymentGate`, a signed-envelope-only facade over the controlled deployment adapter.
- The facade requires the managed release-evidence verifier; callers cannot submit a caller-constructed `ReleaseEvidence` through this facade.
- Verification binds the signed payload to the requested market and artifact digest, checks freshness, and resolves the signer through the pinned managed root store (including revocation and validity checks).
- Only verified evidence is passed to the existing quality gate and artifact-registry verification path.
- Verification failures fail closed and do not call the deployment adapter.

## Safety boundary
This adds a safer deployment entry point; it does not enable deployment. The underlying adapter remains disabled by default and still requires a separately configured target and deployment authorization. The existing lower-level adapter API remains available for compatibility and must not be exposed to untrusted callers. Production bootstrap, protected key custody, independently generated evidence, authenticated provider readback and multi-host verification remain separate requirements.

## Validation
Regression tests cover exact market/artifact binding propagation, reject invalid dependency contracts, and prove rejected evidence never reaches the adapter. The first CI run exposed a concrete test-double compatibility defect; the gate now uses structural dependency contracts. The corrected revision still requires a fresh passing CI run before this change is considered validated.
