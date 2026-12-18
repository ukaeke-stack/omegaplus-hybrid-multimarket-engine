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

## Local use: completed results

Set `APIFOOTBALL_KEY` in a local environment (never in source control), then:

    from omegaplus_engine.data.api_football import ApiFootballClient, import_completed_fixtures
    from omegaplus_engine.data.match_store import CanonicalMatchStore

    client = ApiFootballClient()
    store = CanonicalMatchStore("omegaplus-matches.sqlite")
    try:
        report = import_completed_fixtures(client, store, "2026-12-18")
    finally:
        store.close()

The date parameter represents a Nigeria-local calendar date by default. The
provider query uses `timezone=Africa/Lagos`. A different timezone can be supplied
explicitly for other use cases.

All tests use mocked HTTP responses. No live provider request is made by the
test suite. Before enabling scheduled ingestion, validate the user's API plan,
request quotas, permitted history window, and competition coverage. Do not
assume the free trial includes every endpoint or historical date range.
