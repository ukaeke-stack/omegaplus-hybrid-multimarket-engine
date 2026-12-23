# Durable Global Competition and Season Registry

**Status:** Implemented in the PR branch as a SQLite persistence contract; production database deployment and provider synchronization are not yet enabled.

## Persistence model

- `global_competitions`: immutable canonical competition identity, JSON domain snapshot, content hash and evidence coverage state. Composite primary key: `(sport_id, competition_id)`.
- `competition_provider_crosswalk`: immutable provider namespace/ID mapping to one canonical competition. Composite primary key: `(sport_id, provider, provider_competition_id)`.
- `competition_seasons`: immutable season metadata keyed by `(sport_id, competition_id, season_id)`, with optional start/end dates, status and source reference.

Foreign keys prevent seasons and provider crosswalks from pointing to missing competition identities. SQLite transactions ensure a conflicting provider crosswalk cannot leave behind a partially registered competition. Triggers prevent in-place updates and deletion. A correction must be handled through a future explicit version/review workflow rather than silently rewriting history.

## Query dimensions

The store supports filtering by sport, country code, gender, age group and coverage state, as well as provider-ID resolution and season listing. No fixed country or league allowlist is imposed.

## Operational boundary

This store can use a durable SQLite file and is suitable for local integration tests and a single-process deployment prototype. It is not a substitute for the production persistence decision, concurrent multi-instance database strategy, backups, migrations, admin review controls or provider entitlement checks. The production service must select and validate its durable database before global discovery is enabled.

Competition registration does not prove data access. Season catalogue metadata does not prove historical fixture or result completeness. Market research eligibility remains separately evidence-gated.
