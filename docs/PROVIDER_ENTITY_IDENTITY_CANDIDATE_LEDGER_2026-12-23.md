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


## Explicit human-review service

The new `provider_entity_review.py` service exposes
`approve_provider_entity_candidate`. It requires all of the following from
the reviewer workflow:

- an existing candidate ledger ID;
- an explicit canonical ID (never inferred from the provider display name);
- a non-empty reviewer identity;
- a timezone-aware review timestamp;
- a separate review-evidence reference.

The service reconstructs the provider reference from the immutable candidate
row and writes the decision to `EntityMappingStore`. It does not update or
delete the candidate observation. Only a `verified` mapping is resolvable.
If a provider reference already has a different verified canonical target,
the mapping store quarantines the conflicting review decision and preserves
the previously active mapping.

This is a backend review primitive, not yet a user-facing admin console,
role-based access-control system, or independent authentication boundary.
The reviewer identity is supplied by the trusted caller; production use must
bind that value to authenticated reviewer identity and permissions before
exposing the service over an API.


## Verified alias construction for reconciliation

The `provider_entity_aliases.py` helper builds provider-scoped
`TeamMapping` and `CompetitionMapping` instances from candidate observations
only when the exact provider reference has an active verified decision in
`EntityMappingStore`. Unreviewed candidates are omitted. Candidate display
names are used only as provider-side aliases; canonical IDs always come from
the reviewed mapping ledger.

If two verified provider IDs have normalized display labels that point to
different canonical IDs, alias construction raises instead of selecting one.
This is a fail-closed bridge for reconciliation code that currently consumes
provider labels. It does not itself change fixture records, rewrite historical
observations, or automatically authorize any provider data use. Provider scope
is explicit; additional competition-specific alias scoping and authenticated
reviewer enforcement remain requirements before production exposure.


## Fixture-level canonical identity resolution

`api_football_identity_resolution.py` now provides
`resolve_api_football_fixture_identity`. It resolves a fixture's competition
and both participants by exact provider IDs, using the candidate ledger and
the active verified mapping decisions. It returns one of two states:

- `fully_resolved`: all three provider references have verified canonical
  mappings and the fixture is marked `canonical_identity_eligible`.
- `unresolved`: one or more references are missing or not verified; each
  unresolved reference includes a reason. No name-based fallback is attempted.

This resolver is an explicit gate for downstream canonical identity consumers.
The raw fixture observation store remains a provenance-preserving source
observation store and is intentionally not rewritten or blocked by unresolved
identity. Callers must check `canonical_identity_eligible` before admitting
the fixture to a canonical identity dataset. This helper is not yet wired into
the main fixture CLI's publication path; that integration must preserve raw
observations and expose unresolved counts in ingestion reporting.


## Competition-scoped participant aliases

Verified participant aliases are now built with fixture-linked competition
context. The alias builder joins a participant candidate to a competition
candidate only when both were observed under the same source fixture ID and
the competition candidate has an active verified canonical mapping. The
participant alias is then scoped to that canonical competition ID.

If no verified competition mapping exists for the fixture, the participant
alias remains provider-scoped. Conflicting aliases in that broader scope fail
closed. Competition display labels that resolve to more than one canonical
competition are omitted from the competition-name alias map; they are not
arbitrarily assigned. This avoids confusing a same-name competition label
with a unique global identity.


## Reviewer authentication foundation

A transport-neutral reviewer account store now provides individual reviewer
accounts, salted PBKDF2-HMAC-SHA256 password verifiers, viewer/reviewer/admin
roles, least-privilege permissions, account deactivation, and a one-time
first-administrator bootstrap. Reviewer principals are issued by the account
store that authenticated them; principals from another store or manually
constructed principals are rejected by that store's permission checks.

This is a backend security primitive, not a production authentication system
or admin console. The authenticated approval application-service wrapper now requires a
principal issued by the supplied account store and derives the recorded
reviewer ID from that authenticated principal; callers cannot choose a
different reviewer ID through this entry point. The lower-level helper that
accepts a reviewer ID remains a backend primitive and must not be exposed
directly over a network API. Neither function is yet connected to HTTP routes
or a user-facing admin console. Before remote exposure, add transport-level
rate limiting, secure session/token handling, CSRF protection where
applicable, TLS enforcement, audit events, recovery procedures, and
operational secret management. No reviewer approval endpoint is enabled.
