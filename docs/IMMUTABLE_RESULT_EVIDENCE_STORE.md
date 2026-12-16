# Immutable result evidence storage

The store retains the exact provider response bytes and the exact timestamp
header and signature value used by the verifier, along with source/key identity,
provider timestamp, local verification time, and SHA-256 body fingerprint.

## Re-verification and migration

New rows persist the original HMAC inputs so downstream consumers can verify
the signature again against the exact raw bytes. Existing databases are
upgraded with nullable signature-input columns. Legacy rows remain available
for audit, but have no signature material and must fail closed at normalization.
A verifier must be configured with the corresponding trusted source/key secret.
Re-verification uses the original successful verification timestamp as its
clock reference so archived evidence can be checked without treating it as a
new live response.

## Guarantees and limits

- Exact raw response bytes and signed header values are retained.
- The body is re-hashed at storage and normalization boundaries.
- Identical retries are idempotent; conflicting signature provenance is rejected.
- SQLite triggers reject updates and deletes to evidence rows.
- File-backed databases use WAL and FULL synchronous mode.

This is append-only application-level storage, not tamper-proof WORM storage.
A database owner can replace the database file or remove triggers. Production
hardening still requires restricted permissions, encrypted backups, external
immutable backup retention, and audit monitoring. HMAC authenticates the
response origin under the configured key; it does not prove factual accuracy.

The store does not fetch data, validate provider licenses, map fixture
identities, or decide whether a result is correct. Provider-specific HTTPS
adapters must validate transport, endpoint, status, content type, documented
authentication, and schema. HMAC is only applicable when the provider
documents that exact signature contract.
