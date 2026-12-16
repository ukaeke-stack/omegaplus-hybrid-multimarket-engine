# Authenticated provider result normalization

`AuthenticatedResultNormalizer` converts stored provider evidence into the
canonical `MatchRecord` contract used by independent result reconciliation.

## Trust boundary

- The provider response must first pass the configured evidence verifier and be
  retained by `ImmutableResultEvidenceStore`.
- A separately reviewed fixture map binds provider fixture IDs to canonical
  match ID, kickoff (UTC), competition, and team names.
- Provider-supplied team names, competition labels, and kickoff timestamps are
  deliberately ignored for canonical fixture identity.
- Only an explicit finished status is accepted; live, scheduled, postponed,
  abandoned, and unknown statuses fail closed.
- Scores must be non-negative JSON integers; booleans and numeric strings are
  rejected rather than silently coerced.
- The canonical record's source is the authenticated evidence source ID, so
  `reconcile_result_sources` can enforce its configured independent-source
  allowlist.

## Provider-specific schemas

Use `ProviderResultFieldMap` to configure exact field names for each provider.
No fuzzy matching or undocumented assumptions are made. A provider whose score
is nested or encoded differently needs a dedicated adapter that validates its
documented schema before constructing the canonical mapping.

## Remaining integration

This normalizer does not fetch HTTP data, establish provider terms, create
fixture mappings, or decide source independence. Operators must provision
provider credentials and source trust policies outside source control. A
deployment should connect the normalized records to the existing two-source
reconciliation and settlement pipeline only after those controls are reviewed.
