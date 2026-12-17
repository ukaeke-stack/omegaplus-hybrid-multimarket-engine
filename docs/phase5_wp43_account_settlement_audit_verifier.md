# Phase 5 WP43 — Account settlement audit reader and verifier

## Scope
Adds an explicit verifier for account-owned settlement audit rows. It reads only through the ledger's account/market/candidate-scoped query and verifies the report's settlement identities exactly match those persisted rows.

## Checks
- Over 2.5 market only; exact account, market and candidate scope.
- One-to-one, duplicate-free settlement/forecast identity coverage.
- Stored full-time goals and derived Over 2.5 outcome consistency.
- Timezone-aware settlement/retrieval timestamps and retrieval not before settlement.
- Structured consensus provenance schema, account/forecast identity, FT marker and active policy version.
- Immutable fixture-binding fingerprint and canonical fixture ID match.
- Trusted source allowlist, source-to-independence-group mapping, minimum independent count, distinct source/group IDs.
- One distinct well-formed SHA-256 provider payload hash per source.
- Deterministic account/forecast/consensus settlement ID.
- Deterministic per-event and batch audit fingerprints.

## Trust boundary
The verifier checks persisted provenance against the active policy and immutable account binding. It does not re-fetch provider data or cryptographically re-authenticate provider payloads. The authenticated provider ingestion and normalization path remains responsible for proving that normalized fixture identity, FT status and scores derive from signed raw payloads. The disabled verifier remains the default until that upstream path is audited and explicitly configured.

## Validation status
Tests are added in the corresponding test module. No test or CI success is claimed until a runner reports it.
