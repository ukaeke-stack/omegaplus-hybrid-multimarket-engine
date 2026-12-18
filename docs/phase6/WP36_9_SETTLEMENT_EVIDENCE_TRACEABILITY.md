# WP36.9 — Settlement-to-Evidence Traceability

## Delivered

- The raw evidence store can resolve records by exact provider/source ID and SHA-256 digest. Each returned row is re-read through the store's digest integrity check.
- The settlement writer can be configured with the raw evidence store. In that mode, every authenticated result must resolve to exactly one persisted, chronology-accepted raw response whose bytes and digest match the HMAC-verified payload.
- The immutable account-scoped settlement provenance records each evidence ID, source ID, raw-body digest, verified payload digest, key ID, signature algorithm, and retrieval timestamp.
- The settlement audit verifier can be configured with the same evidence store. It reopens each referenced record, checks the stored digest and chronology state, and verifies the exact source set before returning an audit proof.
- If traceability is enabled but any referenced raw record is absent, quarantined, corrupt, mismatched, or does not cover the trusted source set, verification fails closed.

## Account isolation

Evidence records are provider-level source artifacts and are not themselves duplicated per account. Account isolation remains enforced by the settlement ledger: the provenance references are stored only inside the immutable settlement row keyed by account, and audit reads only the requested account's settlements. The verifier does not expose other accounts' settlement references.

## Authentication and trust limits

This path records HMAC key IDs and algorithm metadata. The HMAC verifier authenticates the exact payload bytes against locally configured key material; it does not create a provider identity or trust-registry version. No trust-registry version is fabricated for this HMAC-only flow. Provisioning and source-to-key authorization remain operator responsibilities. The provider-level raw evidence capture and the settlement evidence verifier are separate boundaries; callers must persist the exact same raw bytes before settlement.

## Compatibility and enforcement

The raw evidence store is an optional dependency for backward compatibility with existing synthetic settlement tests. When supplied to the writer, missing or ambiguous raw evidence prevents settlement. When supplied to the audit verifier, missing evidence references or unavailable records prevent an audit-backed proof. Production settlement integrations must configure both dependencies; a verifier without the store reports that raw evidence was not checked.

## Limits

- This does not connect a live provider or fetch network responses.
- SQLite triggers and local SHA-256 checks do not prevent a privileged database replacement or rewrite; external signed/off-host checkpoints remain future work.
- No provider credentials or production keys are included.
- No wagering or bookmaker execution is enabled.

## Verification

Added tests cover source-and-digest lookup, successful persisted-evidence-linked settlement and audit, and rejection when evidence records are missing. These tests are not claimed as passing until a CI run includes the latest branch head.