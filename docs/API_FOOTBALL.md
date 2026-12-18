# API-Football integration

## Credential boundary

The client reads its credential from the `APIFOOTBALL_KEY` environment variable.
Do not commit the key, paste it into source code, or print it in logs. The service
must receive it through the hosting provider's secret/environment-variable UI only
after deployment is explicitly authorized.

## Current adapter behavior

- Uses API-Football v3 at `https://v3.football.api-sports.io`.
- Sends the key in the `x-apisports-key` request header.
- Requests fixtures by date in the Africa/Lagos timezone by default and follows the provider's page count.
- Uses bounded retries for network errors, HTTP 429, and HTTP 5xx.
- Treats HTTP 401/403 as a credential or subscription failure.
- Converts completed FT/AET/PEN fixtures to canonical MatchRecord values for historical result ingestion.\n- Separately maps scheduled/live fixture metadata to FixtureRecord values, without fabricating scores, in CanonicalFixtureStore.
- Skips live, scheduled, postponed, cancelled, and unsettled-score fixtures.
- Stores each source observation in CanonicalMatchStore; later corrections are
  retained as separate observations rather than overwriting history.

## Local use

Set `APIFOOTBALL_KEY` in a local environment (never in source control), then:

    from omegaplus_engine.data.api_football import ApiFootballClient, import_completed_fixtures
    from omegaplus_engine.data.match_store import CanonicalMatchStore

    client = ApiFootballClient()
    store = CanonicalMatchStore("omegaplus-matches.sqlite")
    try:
        report = import_completed_fixtures(client, store, "2026-12-18")
    finally:
        store.close()

Pre-match fixture queries default to Africa/Lagos so a requested date represents\nthe Nigeria-local calendar day. Override the timezone explicitly only when needed.\n\nAll tests use mocked HTTP responses. No live provider request is made by the
test suite. Before enabling scheduled ingestion, validate the user's API plan,
request quotas, permitted history window, and competition coverage. Do not
assume the free trial includes every endpoint or historical date range.
