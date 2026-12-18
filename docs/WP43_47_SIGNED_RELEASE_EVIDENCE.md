# WP43.47 — Cryptographically signed release evidence

## Change
- Added a strict Ed25519 verification boundary for release evidence.
- Signatures cover a domain-separated canonical JSON payload.
- The payload binds exact market identity, artifact digest, evidence results, holdout sample count, calibration metrics and a timezone-aware generation timestamp.
- Unknown envelope/payload fields, unknown signing keys, malformed base64, invalid signatures, noncanonical payloads, stale/future evidence and market/artifact substitution fail closed.
- Verified claims are converted into the existing `ReleaseEvidence` type so the existing release gate can consume the verified result.

## Security boundary
- This verifier does not activate deployment and does not establish that a signer is entitled to attest to a particular metric.
- Public keys must be supplied by a separately protected trust source. Caller-supplied key maps are not production key custody.
- The evidence producer must be an independent validation service; signing caller-provided booleans does not make those booleans true.
- Production activation remains disabled until managed signing-root integration, independent evidence production, remote immutable audit, multi-host coordination and deployment-target conformance are verified.

## Tests
Covers valid evidence, unknown signer, tampering, market/artifact mismatch, malformed claims, stale/future timestamps, noncanonical payload and unknown envelope fields.
