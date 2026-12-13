# The Odds API historical snapshot integration

## Provider assessment

The Odds API v4 exposes historical snapshots of bookmaker prices. Its official
documentation states:
- featured-market snapshots begin on 6 June 2020;
- snapshots are spaced at 10-minute intervals initially and 5-minute intervals
  from September 2022;
- additional markets, including period markets, begin on 3 May 2023;
- historical odds retrieval requires a paid usage plan;
- the historical endpoint returns the closest snapshot equal to or earlier
  than the requested timestamp;
- the snapshot response contains the actual snapshot timestamp and event,
  bookmaker, market and outcome data.

Coverage is not uniform across sports, bookmakers, regions or markets. Before
purchasing or activating a plan, inspect historical coverage for the intended
soccer sport keys, UK/EU bookmaker regions and target markets. Historical
request costs are quota-bearing and vary with region and market.

Official references:
- API documentation: https://the-odds-api.com/liveapi/guides/v4/
- Historical data: https://the-odds-api.com/historical-odds-data/
- Terms: https://the-odds-api.com/terms

## Adapter behavior

`OddsApiHistoricalSnapshotAdapter` retrieves one requested historical
snapshot for a sport, region set and market set. The API key is read from
`THE_ODDS_API_KEY` or passed through configuration. It is sent in the
`x-api-key` request header and is never placed in the request URL, raw cache,
normalized data or manifest.

The exact raw JSON response is cached with:
- provider identity;
- exact request URL without credentials;
- local retrieval timestamp;
- complete response payload.

Existing cache files are reused and are not silently overwritten. Delete or
archive a cache explicitly to retrieve a new snapshot.

The adapter uses the provider's returned snapshot `timestamp` as the quote
time. It does not use the bookmaker's mutable `last_update` field as a
substitute. The provider documents that the returned snapshot is the closest
available snapshot at or before the requested cutoff. Quotes for events whose
kickoff is at or before that snapshot are excluded from this pre-match dataset.

The adapter normalizes decimal odds, bookmaker, provider event ID, market,
selection and line into the common market-quote contract. Market periods are
labelled `provider_defined` until a separately reviewed market-key mapping
can reliably identify full-time, half-time and other periods.

## Registry and import

The source is registered as `the-odds-api` and remains disabled by default.
Activation requires the operator to review current subscription terms,
regional/bookmaker coverage, quota costs and data redistribution rights.

After activation and configuring `THE_ODDS_API_KEY`, run:

```bash
omegaplus-import-historical-odds \
  --sport soccer_epl \
  --regions uk \
  --markets h2h,totals \
  --date 2025-08-01T12:00:00Z \
  --registry config/data-sources.json \
  --cache artifacts/raw/odds-api-epl-2025-08-01T1200Z.json \
  --output artifacts/odds-api/epl-2025-08-01T1200Z
```

The command writes normalized quotes and a SHA-256 manifest. The manifest
records the requested cutoff, actual returned snapshot timestamp(s), scope,
bookmakers, markets, raw response hash and normalized output hash.

## Validation constraints

- The adapter does not buy a subscription, provide an API key or activate the
  source automatically.
- No live request or real odds snapshot was downloaded by this implementation.
- A historical snapshot is a discrete observation, not a continuous odds
  history. Do not interpolate between snapshots or claim exact closing odds
  unless the observed snapshot and bookmaker coverage support that claim.
- The API event ID is not yet mapped to canonical results match IDs. A
  separately validated event-to-fixture crosswalk is required before joining
  odds to results or training a model.
- Provider sport/market keys and bookmaker availability must be audited before
  broad ingestion. Do not assume that every requested market exists for every
  event or bookmaker.
- The adapter is a transport and normalization layer, not evidence that any
  particular bookmaker quote was executable by a user at the forecast time.


## Canonical fixture crosswalk

Provider event IDs are not assumed to equal historical-results match IDs.
The odds import CLI accepts an optional canonical results CSV via `--matches`.
When supplied, every pre-match provider event in the snapshot must map to
exactly one canonical fixture using:
- exact home/away orientation after Unicode, case and punctuation normalization;
- an explicit provider-team-name to canonical-team-name JSON alias file when
  names differ;
- kickoff difference no greater than 15 minutes by default.

The crosswalk does not use fuzzy string similarity, does not reverse home/away,
and fails on ambiguous candidates or unmatched provider events. The resulting
`event-crosswalk.csv` is retained and hashed in the import manifest. This is
deliberately strict: an incorrect fixture join can silently corrupt every
downstream market label.

Example with canonical match data:

```bash
omegaplus-import-historical-odds \
  --sport soccer_epl \
  --regions uk \
  --markets h2h,totals \
  --date 2025-08-01T12:00:00Z \
  --registry config/data-sources.json \
  --cache artifacts/raw/odds-snapshot.json \
  --matches artifacts/results/normalized-matches.csv \
  --team-aliases config/team-aliases-the-odds-api.json \
  --output artifacts/odds-snapshot
```

Without `--matches`, quotes remain keyed by provider event ID and must not
be joined to canonical result labels for model training.
