# WP36.2 — Persistent Trust and Verification Audit

## Delivered scope

WP36.2 adds a SQLite persistence boundary in `omegaplus_engine.data.evidence_store.SQLiteEvidenceStore`.

- Trust registries are immutable, versioned snapshots. A new version records the prior version it supersedes; historical snapshots remain readable for reproducing past verification decisions.
- Each snapshot stores public Ed25519 keys, provider/key IDs, validity and revocation timestamps, provenance, and permitted signature scopes. Private keys and provider credentials are never stored.
- A SHA-256 snapshot digest is checked whenever a registry version is loaded. A mismatch fails closed.
- Verification events are persisted with the exact trust-registry version, policy version, verifier version, status, reason code, and decision timestamp.
- Audit rows are chained using SHA-256 over the previous event hash and canonical event representation. The store can verify the chain after restart.
- SQLite triggers reject ordinary UPDATE and DELETE operations against trust snapshots, key rows, and audit rows.
- The verifier accepts an audit sink. If persistence fails, verification raises instead of returning an unpersisted decision.

## Signature scopes

Two explicit scopes are supported:

1. `payload-json-v1`: signs the canonical JSON payload bytes. This is compatible with the first WP36 verifier slice.
2. `provider-bound-json-v1`: signs a canonical, domain-separated binding of provider ID, key ID, schema version, canonicalization profile, and payload digest.

Each trusted key has an explicit allow-list of scopes. A scope not authorized by that key is rejected. Provider integrations must select a scope only when the provider's published signing contract specifies the exact bytes and algorithm. Do not infer or negotiate a signature format from incoming traffic.

## Key rotation procedure

1. Obtain the new public key and its provenance through an operator-reviewed, provider-authenticated channel.
2. Create a new registry version; do not edit the old version.
3. Add the new key with its activation/expiry window. During an intentional overlap, retain the old key only for its documented validity window.
4. When the old key is no longer trusted, create another version with its revocation timestamp set.
5. Preserve the earlier snapshots so old audit decisions can be reconstructed against the registry version actually used at decision time.

The code does not fetch provider keys, trust keys on first use, or automatically approve key rotations.

## Integration example

The application must first persist an operator-approved registry snapshot. Then load that exact version and wire the store into the verifier:

```python
store.save_trust_registry(
    "provider-trust-2026-12-18-v1",
    approved_keys,
    created_at_utc=now_utc,
    supersedes=None,
)
verifier = EvidenceVerifier(
    store.load_trust_registry("provider-trust-2026-12-18-v1"),
    trust_registry_version="provider-trust-2026-12-18-v1",
    audit_sink=store,
)
```

## Security limitations and remaining work

- SQLite triggers protect against routine application-level edits, not a privileged operator who can replace the database file, alter the schema, or rewrite the complete hash chain.
- For stronger tamper evidence, periodically anchor the latest audit hash in a separately controlled system or signed off-host checkpoint. That external anchor is not implemented here.
- The store is a persistence component, not yet wired into a running provider ingestion service or production deployment.
- Registry approval, provider-specific signature contracts, and real provider key provenance remain operator responsibilities.
- Authentication/integrity verification does not establish that a provider's underlying data is accurate, complete, or unbiased.

## Verification

The focused WP36 test job passed 16 tests on the branch. The full repository test job remains blocked during collection by missing unrelated modules referenced by existing strategy-account tests: `omegaplus_engine.strategy.account_forecast_ledger` and `omegaplus_engine.data.result_evidence`. No production provider is connected and no wagering capability is introduced.
