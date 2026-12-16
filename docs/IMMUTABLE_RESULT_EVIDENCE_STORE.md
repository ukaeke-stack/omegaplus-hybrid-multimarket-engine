# Immutable result evidence storage

The ImmutableResultEvidenceStore stores exact response bytes returned by
HMACResultEvidenceVerifier together with provider/key identity, provider
timestamp, local verification timestamp, and the SHA-256 fingerprint.

## Guarantees

- Only a VerifiedProviderPayload instance can be persisted.
- The body is re-hashed at the storage boundary before insertion.
- The pair (source_id, payload_sha256) is unique; retrying the same response is
  idempotent and returns the original evidence row.
- Exact raw response bytes are retained; JSON is not re-serialized.
- SQLite triggers reject updates and deletes to evidence rows.
- File-backed databases use WAL and FULL synchronous mode.

## Operational limits

This is an append-only application-level evidence archive, not tamper-proof
WORM storage. A database owner can replace the database file or remove triggers.
Production hardening should add restricted filesystem/database permissions,
encrypted backups, external immutable backup retention, and audit monitoring.

The store does not fetch data, validate provider licenses, map fixture identities,
or decide whether a result is correct. Provider-specific HTTPS adapters must
validate transport, endpoint, HTTP status, content type, documented provider
authentication, and schema before evidence is passed to a suitable verifier.
HMAC verification is only applicable when the provider documents that exact
signature contract. Other providers need their own verifier implementation.
