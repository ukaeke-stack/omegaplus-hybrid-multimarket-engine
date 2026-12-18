# WP65 — External audit checkpoint anchoring

## Scope
This work adds an injected external-storage boundary for signed WP64 checkpoint
envelopes. It selects no vendor, configures no credentials, and performs no
network requests itself.

## Success contract
1. Verify the signed checkpoint using the configured trusted-key adapter.
2. Canonicalize the complete signed envelope and calculate its SHA-256 digest.
3. Derive a content-addressed anchor ID and call idempotent put-if-absent.
4. Require a stable, nonempty external reference.
5. Retrieve the object and compare the exact bytes and digest.
6. Report anchored only after successful read-back.

A write acknowledgement alone is not success. Storage outage/read-back failure
returns pending; byte mismatch returns failed; invalid trust/signature returns
rejected. Repeating the same request is idempotent if the adapter honours its
contract.

## Adapter requirements
Production adapters must use independently controlled credentials, immutable
or versioned retention, atomic put-if-absent, stable references, and exact
byte retrieval. Document access logs, retention, region, backups, and admin
separation. A mutable public URL is not sufficient as the sole anchor.

## Recovery and monitoring
Retry pending operations with the identical signed payload and content-derived
anchor ID. Never overwrite a conflicting object. A mismatch or identity
collision is an incident for human investigation. Periodically re-fetch
historical references and verify digest and signature against current key
policy. Preserve signed envelopes and receipts; never rewrite a failed receipt
as success. Revoked keys may invalidate historical signatures under current
policy, so retain policy-aware audit records where required.

## Limitations
The library cannot prove vendor immutability, independent administration,
durability, or legal compliance. It does not provide trusted time, WORM
guarantees, transparency-log inclusion, monotonic anti-rollback sequencing,
or proof that a newer checkpoint was not withheld. These require independent
deployment controls.

## Safety and validation
No provider approval/polling, retry dispatch, model training/activation,
deployment, merge, or wagering is performed. Synthetic tests cover success,
idempotent retry, write/read failure, read-back mismatch, later tampering, and
invalid signatures; they do not establish production storage durability or
KMS/HSM conformance.
