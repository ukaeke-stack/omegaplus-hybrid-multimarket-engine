# API-Football integration

## Credential boundary

The client reads its credential from the `APIFOOTBALL_KEY` environment variable.
Do not commit the key, paste it into source code, or print it in logs. The service
must receive it through the hosting provider's secret/environment-variable UI only
after deployment is explicitly authorized.

## Current adapter behavior

- Uses API-Football v3 at `https://v3.football.api-sports.io`.
- Sends the key in the `x-apisports-key` request header.
- Requests fixtures by date in the `Africa/Lagos` timezone by default and follows pagination.
- Uses bounded retries for network errors, HTTP 429, and HTTP 5xx.
- Treats HTTP 401/403 as a credential or subscription failure.
- Historical result ingestion maps FT/AET/PEN fixtures to canonical `MatchRecord` values.
- Pre-match ingestion maps scheduled/live fixture metadata to `FixtureRecord` values,
  without inventing scores, and stores observations in `CanonicalFixtureStore`.
- Pre-match status changes and historical score corrections are retained as separate
  observations rather than overwriting previous evidence.

## Local CLI use

Set `APIFOOTBALL_KEY` in the local environment only (never in source control).

Import completed results:

    omegaplus-api-football-import --date 2026-12-18

Import scheduled/live fixture observations:

    omegaplus-api-football-fixtures --date 2026-12-18 --timezone Africa/Lagos

The results command writes to `OMEGAPLUS_MATCH_DB` or
`omegaplus-matches.sqlite`. The fixture command writes to
`OMEGAPLUS_FIXTURE_DB` or `omegaplus-fixtures.sqlite`. The fixture command also returns a read-only quality audit over the persisted
observation database. It reports missing fields, duplicate fingerprints,
timezone-invalid timestamps, suspicious pre-kickoff status observations, and
kickoff conflicts exceeding the default five-minute tolerance. Its output includes
`mutations_performed: 0`; findings require review and do not rewrite provider
observations. Both commands print aggregate results only, not credentials or raw
provider payloads.

The date parameter represents a local calendar date in the selected timezone.
The provider query uses that timezone when requesting fixtures.

All tests use mocked HTTP responses. No live provider request is made by the
test suite. Before enabling scheduled ingestion, validate the user's API plan,
request quotas, permitted history window, and competition coverage. Do not
assume the free trial includes every endpoint or historical date range.


## Fixture statistics endpoint

API-Football documents `GET /fixtures/statistics?fixture=FIXTURE_ID` for per-team
match statistics, including Total Shots, Shots on Goal, Corner Kicks, Yellow Cards
and Red Cards. The optional `half=true` parameter requests half-time breakdowns;
the provider documentation states half-specific statistics begin with the 2024
season. A `204 No Content` response is treated as unavailable statistics, not as
a zero-valued match.

Official endpoint reference:
https://www.api-football.com/documentation-v3#tag/Fixtures/operation/get-fixtures-statistics

### Coverage and data-quality restrictions

- Competition-season metadata can expose `coverage.fixtures.statistics_fixtures`
  and `coverage.odds`. The competition catalogue adapter preserves these flags
  per season; a missing flag remains unknown, not false or true.
- A `true` coverage flag is not a guarantee of complete statistics for every
  fixture. A false or unknown flag blocks assumptions of availability.
- The statistics adapter stores provider labels and raw values, maps only
  explicitly recognized count metrics, preserves nulls, and never substitutes
  goals, possession or other proxies for missing shots/corners/cards.
- Fixture statistics are fetched per explicit provider fixture ID with a bounded
  batch size. This is not an unrestricted historical crawler.
- Historical training eligibility additionally requires completed-fixture
  identity, licensed plan entitlement, season/competition coverage, stable metric
  definitions, sufficient sample depth, correction history and point-in-time
  provenance. Statistics observations alone are not settled outcomes.
- The provider's competition coverage and plan entitlement must be checked
  against the actual account before use. Tests use mocked responses; no live
  statistics request or historical statistics import has been verified.
