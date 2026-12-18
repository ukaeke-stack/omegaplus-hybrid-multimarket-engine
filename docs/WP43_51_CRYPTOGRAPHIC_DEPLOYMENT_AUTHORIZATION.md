# WP43.51 — Cryptographically Enforced Deployment Authorization

## Change
The public signed-deployment facade now requires two independent statements:

1. Signed release-quality evidence, verified by the existing release-evidence trust store.
2. A separately signed deployment authorization, verified against a distinct, pinned trust-root store whose purpose is `deployment_authorization`.

The authorization binds the exact market ID, artifact digest, and release ID. It carries an authorization ID, nonce, issue time, and expiry. Its validity window is capped at 15 minutes. Ed25519 signatures use a dedicated domain separator and strict canonical JSON envelope/payload schemas.

The verifier consumes the authorization ID and nonce in a durable SQLite replay ledger with uniqueness constraints and append-only triggers. A consumed authorization cannot be replayed, including after verifier restart. Unknown/revoked/expired signing roots, wrong trust-store identity, malformed signatures, altered payloads, scope mismatches, future/expired tokens, and replay attempts fail closed.

## Deployment flow
The signed deployment facade verifies the signed quality evidence, then verifies and consumes the independent authorization, and only then calls the internal deployment core. The core rejects a missing authorization identifier. A quality-gate pass alone is no longer sufficient to reach deployment execution.

The issuer-side encoding helper accepts an externally held Ed25519 signer. The verifier does not mint tokens or hold private signing keys. Issuance must be performed by a separately governed policy authority, not by the model-quality process itself. The deployment authorization trust store must be bootstrapped out of band and kept separate from the release-evidence store.

## Limitations and operational boundary
- The Python underscore convention is not an in-process security sandbox. Production composition must expose the signed facade and keep the adapter/core inaccessible to untrusted callers.
- The replay ledger is durable SQLite, not a remotely immutable multi-host consensus ledger. A single authoritative durable store is required until a production-grade shared replay service is implemented.
- Root-store separation is enforced by distinct pinned store IDs at verifier construction; operators must provision genuinely separate databases and protected bootstrap roots.
- This change does not establish production key custody, independent policy authority deployment, remote audit immutability, or a real serving target. Deployment remains disabled by default until those controls are implemented and verified.
- No autonomous wagering, bookmaker integration, or financial execution is authorized or enabled.

## Validation
Tests cover valid authorization, exact market/artifact/release binding, expiry/future timestamps, bounded lifetime, purpose separation, tampering/unknown signer rejection, replay rejection, persistence across verifier restart, trust-store identity pinning, and facade fail-closed behavior when authorization is missing or rejected.
