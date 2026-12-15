# Historical dataset quality audit

## Scope

`audit_historical_dataset` audits already-authorized, in-memory
`CanonicalMatchV2` records and optional source-native feature sidecars. It
does not download datasets, inspect remote providers, or infer expected seasons.
Expected season lists must be supplied explicitly by an operator from reviewed
competition requirements or evidence.

## Checks

- observed seasons by competition and explicitly expected-but-missing seasons;
- duplicate canonical match IDs;
- duplicate fixture keys using competition, season, date and ordered home/away
  team identities;
- conflicting full-time scorelines for duplicate fixture keys;
- conservative Unicode/whitespace/case team-name collision candidates;
- date-only versus timestamp-verified record counts;
- optional feature availability, with null/blank values counted as missing and
  numeric zero retained as a real observed value.

Team-name normalization is diagnostic only. It does not merge clubs, infer
aliases, or change source-native names. Duplicate fixture detection is a
candidate review signal; records from different sources should retain their
provenance and must not be discarded automatically.

## ML and commercial safeguards

The report always returns `training_eligible: false`. Structural completeness
is not proof of legal permission, representative sampling, correct timestamps,
point-in-time availability, feature validity or predictive usefulness. Source
purpose approvals remain controlled by the separate source registry.

Date-only records are explicitly counted separately because they cannot safely
be assigned fabricated kickoff times for kickoff-ordered rolling features.
Optional feature values are not imputed; null/blank is never converted to zero.

## Current limitations

This increment is a reusable audit function with tests. It is not yet a
provider-specific season downloader, a full raw-file ingestion audit, a
dashboard, or an automatic alias-resolution service. No historical corpus was
downloaded or audited in this change.
