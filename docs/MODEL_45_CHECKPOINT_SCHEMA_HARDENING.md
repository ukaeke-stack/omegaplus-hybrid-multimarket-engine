# MODEL-45 — Signed checkpoint schema hardening

Tightens checkpoint construction at the trust boundary. Boolean values are no
longer accepted as integer schema versions, malformed ISO-8601 issuance times
produce stable validation errors, and checkpoint creation requires an actual
timezone-aware datetime when an explicit time is supplied.

These checks prevent Python's bool/int subtype relationship and malformed
timestamp inputs from weakening the archive parser's schema contract. They do
not establish timestamp authority, signer trust, key revocation, external
retention, or production cryptographic strength.
