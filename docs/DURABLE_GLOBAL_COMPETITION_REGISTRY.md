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


## Coverage reporting

The store exposes a deterministic `coverage_report(sport_id=...)` summary with counts by country, gender, age group, domestic/international scope, competition type and evidence coverage level. The report is a catalogue inventory aid for administrators. It deliberately labels its interpretation as catalogue counts only; it must not be used as a proxy for fixture availability, result completeness, data rights, chronological training eligibility or market readiness.

A country or competition missing from the report means it is not currently registered in this store. It does not establish that the competition does not exist or that a provider cannot supply it.


## Authenticated administration endpoint

The WSGI runtime exposes `GET /api/v1/admin/competition-coverage` behind the existing service Basic Authentication boundary. It requires an explicitly configured `OMEGAPLUS_COMPETITION_REGISTRY_DB` path; without it the endpoint returns service-unavailable and does not create a default database. The endpoint is read-only and accepts exact-match filters for sport, country, gender, age group and coverage level, plus bounded `limit` (1–500) and non-negative `offset`.

Example query:

```text
/api/v1/admin/competition-coverage?sport_id=football&country_code=GB&limit=50&offset=0
```

The response reports the total number of matching competitions and the number returned on the current page. Dimension and evidence-gap summaries are explicitly scoped to the returned page (`page.summary_scope=current_page`); clients must not mistake those page summaries for global totals. The endpoint returns no-store and standard security headers. It does not expose credentials, database paths, fixture-level records or prediction controls.


## Browser administration console

Authenticated administrators can open `GET /admin/competition-coverage`. The page is a dependency-free, read-only interface over the JSON endpoint above. It provides filters for sport, country, gender, age group and coverage level; bounded pagination; matching/returned counts; provider-reference and evidence-gap summaries; coverage-level chips; and a competition table with market compatibility status.

The HTML response uses a fresh request-scoped nonce for its inline stylesheet and script. Its Content Security Policy permits only those nonce-bearing assets and same-origin API requests. The page and API are served with `Cache-Control: no-store`. The console does not create or configure a registry database, synchronize providers, modify competition records, or grant market/live-serving eligibility. A configured registry file is still required for data to load.


## Read-only registry diagnostics

The authenticated administration API also exposes
`GET /api/v1/admin/competition-registry-health`. It opens the explicitly
configured registry in SQLite read-only mode and reports SQLite-level checks:
foreign-key enforcement, JSON query support, quick integrity check, required
indexes and journal mode. The browser console displays these diagnostics.

A healthy result means only that the configured SQLite file passes those
specific checks. It does not establish provider connectivity, source freshness,
backup recoverability, multi-instance safety, deployment durability, legal
rights, fixture/result completeness, chronological training eligibility or
prediction readiness. The endpoint returns service-unavailable when the
registry is not configured or cannot be opened; it never creates a missing
database.

SQLite may create transient or persistent `-wal`/`-shm` coordination sidecar
files when a read-only connection accesses a database in WAL mode, depending on
SQLite version and filesystem permissions. Their presence is not evidence that
registry records were modified. The regression suite therefore verifies that
read-only access leaves the database file bytes unchanged and rejects write
operations; it does not promise that SQLite will never create WAL coordination
sidecars.
