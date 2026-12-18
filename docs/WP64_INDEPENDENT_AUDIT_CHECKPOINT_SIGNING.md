# WP64 — Independently controlled audit checkpoint signing

## Scope
WP64 adds a cryptographic signing boundary for the portable checkpoint envelope.
Signing and verification are dependency-injected. This repository does not
generate, store, or retrieve private keys and does not call a remote service.

## Signing
1. Create and verify a human-reviewed WP62 checkpoint.
2. Export the deterministic WP63 envelope.
3. Submit the envelope's canonical JSON bytes to a signer adapter backed by an
   independently controlled KMS/HSM or signing service.
4. Store the returned signed envelope outside the repository/database.

The initial algorithm allowlist is Ed25519. Key IDs are explicit metadata;
private key material must never enter source control, test fixtures, logs, or
the local SQLite registry.

## Verification and trust policy
Verification validates the signed-envelope schema, algorithm allowlist, and
underlying WP63 digest before invoking the verifier adapter. The adapter owns
trusted key resolution, key identity, key status, revocation, and signature
verification. Missing adapters, malformed signatures, unsupported algorithms,
exceptions, revoked/unknown keys, and invalid signatures fail closed.

A valid signature proves only that a trusted key signed the exact canonical
payload under the verifier's configured trust policy. Reviewer metadata is
still an assertion inside that payload; signing does not independently prove
the human's identity or the checkpoint's timestamp.

## Rotation and recovery
Maintain key IDs and public-key trust records outside this repository. Rotate
by adding a new trusted key before retiring the old one; preserve old public
verification material for historical records where policy permits. On
compromise, revoke the affected key in the external trust service and reject
signatures under it according to the incident policy. Recovery requires a
new human-reviewed checkpoint and a new signature from a trusted key. Never
rewrite old signed envelopes.

## Threat boundaries
- No remote anchor, trusted timestamp, immutable storage, or delivery receipt
  is implemented in WP64.
- No private key is accepted as an API argument or persisted.
- A local attacker can replace both a checkpoint and its unsigned export; an
  independently stored signature is needed to detect that substitution.
- Replay and rollback detection require external monotonic sequence/retention
  policy. A signature alone does not prove that a newer checkpoint was not
  withheld.
- Test signer/verifier implementations are synthetic and provide no security.

## Safety
No provider is approved or polled. No retry is dispatched. No model is trained
or activated. No deployment, merge, or wagering is performed.

## Validation
Tests exercise the adapter boundary, payload alteration, malformed signature,
unsupported algorithm, missing verifier, and revoked-key rejection. They do
not establish conformance of any production KMS/HSM adapter.
