# WP43.50 — Enforce the signed deployment entry point

## Change
- Remove the public ControlledDeploymentAdapter.deploy(policy_evidence=...) entry point.
- Rename the lower-level operation to _deploy_verified_evidence, marking it as an internal execution primitive.
- Make SignedEvidenceDeploymentGate require that internal primitive and keep deploy(signed_evidence=...) as the supported public deployment API.
- Update adapter tests to exercise the internal execution primitive directly and add a regression test that the adapter exposes no public unsigned deploy method.

## Security boundary
The adapter no longer offers a public method that accepts caller-constructed ReleaseEvidence. The supported public facade verifies signed evidence through ManagedReleaseEvidenceVerifier, including market/artifact binding, freshness, root validity, and revocation, before invoking internal deployment execution.

Python underscore visibility is an API boundary, not a sandbox against arbitrary in-process code: trusted application code can still deliberately call private methods. Production composition must expose the signed facade rather than the adapter/core. This change does not provide production key custody, protected bootstrap, multi-host enforcement, or independent evidence generation.

## Safety
Deployment remains disabled by default and no production target is configured by this change. No wagering or financial execution is enabled.

## Validation
CI must verify the adapter's unsigned public entry point is absent, the signed facade invokes the internal execution path, and existing idempotency, rollback, reconciliation, and readback protections remain intact.