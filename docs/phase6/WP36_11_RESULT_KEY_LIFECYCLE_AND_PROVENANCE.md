# WP36.11 — Result key lifecycle and settlement authentication provenance

## Implemented

- Added immutable `HMACSigningKey` records with source/key identity, secret material, explicit validity interval, optional revocation timestamp and operator provenance.
- Added versioned HMAC keyring support. A versioned keyring requires an explicit operator-assigned registry version; duplicate identities are rejected.
- HMAC verification enforces that the signed timestamp falls inside the key validity interval and rejects keys revoked at verification time.
- Verified result evidence carries its key-registry version. Legacy dictionary keyrings remain supported for compatibility but are explicitly unversioned (`null`), not mislabeled as a provider trust-registry snapshot.
- Settlement provenance now records each source's key ID, authentication algorithm and optional key-registry version.
- Settlement audit verification validates that authentication metadata covers exactly the trusted source set and rejects malformed key metadata.

## Rotation and revocation semantics

Rotation is represented by separate immutable key IDs and validity windows within an operator-provisioned keyring version. The verifier can accept the new key while rejecting an old key outside its validity interval. Revocation is fail-closed at verification time. This implementation does not distribute keys, persist secrets, prove the operator's ownership claims, or automatically create new registry versions.

## Important distinction

The result-settlement path currently uses HMAC-SHA256, not the Ed25519 provider-evidence trust registry. Its `key_registry_version` is an explicitly assigned version for the local HMAC keyring only. It must not be interpreted as the Ed25519 trust-registry version.

## Verification

New tests cover version binding, overlapping rotation windows, expired/invalid keys, revocation, unknown keys, duplicate identities and unversioned legacy behavior. CI inclusion and actual test execution must be confirmed against the latest branch head before declaring this work verified.
