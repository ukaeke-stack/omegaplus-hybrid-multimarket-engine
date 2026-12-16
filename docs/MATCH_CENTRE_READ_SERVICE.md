# Match Centre read-service contract (APP-32)

## Implemented boundary

`MatchCentreReadService` is a framework-neutral, authorization-gated read
service over the APP-31 `FixtureStore`. It requires a host-supplied
`MatchCentreAuthorizer` and an authenticated principal. The service checks
the `match_centre:read` permission before querying data. There is no
permissive default authorizer.

The host application remains responsible for authenticating requests,
creating the principal, selecting session/token/cookie policy, CSRF controls,
rate limiting, transport security and mapping service errors to HTTP status
codes. No web framework or authentication mechanism is selected in this PR.

## Query contract

The service supports:
- `date_wat`: optional Nigeria calendar date, `YYYY-MM-DD`.
- `statuses`: any subset of scheduled, live, completed, postponed, cancelled,
  abandoned.
- `competition_id` and case-insensitive search over competition, country,
  home team, away team and season.
- Stable kickoff ascending/descending sort and bounded offset pagination.
- `include_stale`: false by default; stale rows can be requested but are
  explicitly marked stale.
- Required timezone-aware `as_of_utc`, supplied by the host clock for
  deterministic freshness evaluation.

## Response

Returns `data`, `pagination`, `source` and normalized `query` metadata.
Fixture rows preserve canonical IDs, status, score when present, source
provenance, retrieval time and verification assertion. Source metadata reports
disconnected/available/degraded state, observation counts, freshness window,
stale exclusions, unverified counts and conflict counts.

Identity conflicts and cross-provider disagreements are read diagnostically
only so they can be counted; conflicting rows are never included in normal
fixture results. Empty storage is reported as `disconnected`, not as a
successful empty live feed. The default freshness window is six hours,
matching the existing Match Centre prototype's current freshness convention.

## Deliberately not implemented

The repository has no selected HTTP server framework, application entrypoint,
authentication middleware, identity provider or session/token contract.
Its Python package declares no runtime dependencies. Therefore this change
does not invent an HTTP route, bearer-token scheme, cookie/session design or
browser endpoint. The browser Match Centre still displays its honest
not-connected state until a host API and authentication contract are approved.
No provider is connected, no fixture records are added, and no deployment or
credentials are changed.

Next integration gate: select the host runtime and authentication/session
contract, then add the thin HTTP adapter and asynchronous browser client around
this tested service without changing fixture trust rules.
