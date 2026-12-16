# Authenticated provider result normalization

`AuthenticatedResultNormalizer` converts stored provider evidence into the
canonical `MatchRecord` contract used by independent result reconciliation.

## Cryptographic trust boundary

A configured `HMACResultEvidenceVerifier` is mandatory. Before parsing a
stored row, the normalizer re-verifies the original timestamp header and
signature against the exact stored response bytes and trusted source/key
identity. It checks that the signed timestamp agrees with the separately
stored provider timestamp and that the raw body matches its SHA-256 fingerprint.
Legacy rows without original signature inputs are rejected. The archived
verification timestamp is used as the verification clock to support later
audits without weakening the original freshness check.

## Fixture and result validation

- A separately reviewed fixture map binds provider fixture IDs to canonical
  match ID, kickoff (UTC), competition, and team names.
- Provider-supplied team names, competition labels, and kickoff timestamps are
  ignored for canonical fixture identity.
- Only an explicit finished status is accepted.
- Scores must be non-negative JSON integers; booleans and numeric strings fail.
- The canonical record retains the authenticated source ID for reconciliation.

Use `ProviderResultFieldMap` for exact provider field names. No fuzzy matching
or undocumented assumptions are made.

## Remaining integration

This normalizer does not fetch HTTP data, establish provider terms, create
fixture mappings, or decide source independence. It is not yet wired to the
reconciliation and settlement pipeline. Operators must provision credentials
and source trust policies outside source control. Authenticated evidence is
not proof that the reported score is factually correct.
