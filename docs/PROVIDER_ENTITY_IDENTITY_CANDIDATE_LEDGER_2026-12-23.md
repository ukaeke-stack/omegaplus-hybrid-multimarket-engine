# API-Football Provider Entity Candidate Ledger — 2026-12-23

## Purpose

The API-Football fixture importer now preserves provider-side competition and team identifiers as explicit identity observations. These observations are not canonical mappings and do not authorize a provider ID to resolve to a canonical entity.

## Data captured

For each fixture imported through the authorized fixture CLI, the candidate ledger records:

- provider ID and provider namespace (`api-football`, `api-football-v3`);
- sport scope (`football`);
- entity type (`competition` or `participant`);
- external provider ID and observed display name;
- source fixture ID and evidence reference;
- UTC observation timestamp and deterministic fingerprint.

The candidate ledger is stored in the same SQLite database file as the fixture observation store, in a separate `provider_entity_candidates` table. It is append-only and deduplicates identical candidate observations by fingerprint.

## Authorization boundary

The importer checks the provider authorization for collection and retention for each competition before writing fixture observations or entity candidates. The candidate store is optional for direct library callers; the supported CLI enables it and persists it alongside fixture observations.

The candidate ledger stores only provider identity observations. It does not store API credentials, raw response payloads, or result-publication timestamps.

## Review and resolution

- Candidate observations do not automatically create verified mappings.
- Names are labels, not canonical identifiers.
- Existing `EntityMappingStore` remains the separate append-only review-decision ledger.
- A candidate must be reconciled against a canonical entity and explicitly reviewed before a verified mapping can be recorded.
- Conflicting verified mappings remain subject to the existing quarantine behavior.

## Validation

The implementation adds tests for importer integration, three-entity extraction, candidate deduplication, append-only enforcement, and CLI compatibility. The complete Python test suite passed locally on branch head `d26c0f00b7c5652230791e22273e66121b654973`; Python CI and the MODEL-12 workflow were queued at the time of this document's creation.

## Remaining limitations

- The ledger is not yet a human-facing review console.
- No production canonical competition/team crosswalk has been populated.
- Candidate capture does not mean a fixture is canonicalized or eligible for model training.
- No live API-Football call was made during this implementation session.
- Strict historical training eligibility remains zero until kickoff and independently evidenced first-result-availability requirements are satisfied.
