# WP43.52 — Independent Authorization Authority and Trust Bootstrap

## Implemented
- Added a purpose-bound trust-bootstrap envelope for the two trust domains: `release_evidence` and `deployment_authorization`.
- Bootstrap verification requires an externally supplied SHA-256 fingerprint of an offline Ed25519 bootstrap public key and an exact expected store ID and purpose.
- The signed envelope binds purpose, store identity, root-bundle bytes, and bootstrap public key. The signature uses its own domain separator.
- Strict field sets, canonical JSON, canonical base64, Ed25519 key/signature lengths, payload identity, and signature verification are enforced.
- Added `open_bootstrapped_signing_roots`; a managed root database is opened only after successful bootstrap verification.
- Corrected the signing-root update domain separator to use a binary NUL terminator rather than the literal characters backslash-x-zero-zero. Root-update signers and verifiers now agree on the intended domain separation.

## Security model
The offline bootstrap key is the trust anchor. Its private key must remain outside the application runtime, preferably in an offline signing ceremony or HSM. Runtime configuration must pin the SHA-256 fingerprint through a protected deployment secret/configuration channel. Each purpose uses a different expected store ID, database, and independently provisioned root bundle. A bootstrap bundle for one purpose cannot initialize the other purpose.

The application receives only public root material. This module does not generate, import, or store bootstrap private keys and does not automatically issue deployment authorizations. Authorization issuance remains a separate policy-authority responsibility.

## Operational limitations
- Code cannot prove that an operator's pinned fingerprint was delivered securely. The fingerprint itself must be verified out of band and protected from runtime modification.
- This implementation does not provision an HSM, offline ceremony, secret manager, key quorum, or deployment-policy service. Those infrastructure components remain unconfigured.
- SQLite root storage and the replay ledger are not a multi-host consensus or remotely immutable audit service.
- The bootstrap signer is a single offline trust anchor, not threshold/m-of-n signing. Multi-person ceremony and key-custody controls remain operational requirements.
- No production deployment is enabled by this change. No bookmaker connection, wagering, or financial execution is enabled or authorized.

## Validation
New tests cover valid bootstrap, wrong purpose, wrong store, wrong signer fingerprint, malformed fingerprints, tampered signatures, non-canonical envelopes, purpose separation, and persistent store reopening. Existing root rotation and deployment authorization tests run in the repository CI suite.
