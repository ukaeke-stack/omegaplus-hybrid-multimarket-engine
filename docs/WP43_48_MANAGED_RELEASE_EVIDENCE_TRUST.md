# WP43.48 — Managed release-evidence signing trust

## Implemented
- Added a managed verifier that resolves release-evidence public keys from a durable Ed25519 signing-root manager.
- Requires a separately pinned signing-root store identity; raw caller-supplied public-key maps are not accepted at this boundary.
- Enforces the `release_evidence` purpose argument and the root manager's revocation and validity-window checks.
- Holds the signing-root verification lease throughout signature verification so a concurrent root rotation/revocation cannot race an in-flight check.
- Reuses WP43.47's strict canonical envelope verification and exact market/artifact binding.

## Security boundary
The signing-root manager must be provisioned as a dedicated release-evidence authority, with its own protected bootstrap and durable database. The type system cannot prove that an operator has not reused the same root store for another purpose; production bootstrap must enforce distinct pinned store IDs and isolated storage. No private keys, provider credentials, or deployment credentials are stored in this code.

This does not yet wire the verifier into the controlled deployment adapter or establish independent evidence generation. It therefore does not enable production deployment.
