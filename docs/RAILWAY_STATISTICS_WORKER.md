# OMEGAPLUS autonomous data-acquisition worker

This is a data-collection service, not a prediction-serving process. Deploy it
as a separate Railway service for
`ukaeke-stack/omegaplus-hybrid-multimarket-engine`. Never attach it to the
legacy Omegaplus application or its database.

## Start command

```bash
omegaplus-data-acquisition-worker
```

The supervisor runs the completed-results backfill and statistics backfill in
one process, on one host, so both workers can use the same persistent SQLite
volume.

## Required persistent storage

Attach one persistent volume to this service and use paths on that volume:

- `OMEGAPLUS_MATCH_DB=/data/omegaplus-matches.sqlite`
- `OMEGAPLUS_STATISTICS_DB=/data/omegaplus-statistics.sqlite`
- `OMEGAPLUS_SCHEDULER_DB=/data/omegaplus-scheduler.sqlite`

The results worker imports completed fixtures from API-Football by local date,
one provider page per scheduler interval. It advances a durable date/page
cursor from the configured start date through the current Africa/Lagos date.
The statistics worker then selects completed fixtures from that same match
database and requests one fixture's statistics per interval.

## Provider access and explicit opt-in

Only set these after confirming that the API-Football subscription permits the
fixture and statistics endpoints and the intended historical storage/model
training use:

- `APIFOOTBALL_KEY`: secret; never put it in Git.
- `OMEGAPLUS_API_FOOTBALL_RESULTS_BACKFILL_ENABLED=true`
- `OMEGAPLUS_RESULTS_BACKFILL_START_DATE=YYYY-MM-DD`: choose the historical
  starting date only after checking provider coverage and quota.
- `OMEGAPLUS_API_FOOTBALL_STATISTICS_ENABLED=true`

Both collectors default to disabled. The results collector refuses to start
when enabled without a start date. Authentication/permission failures are
quarantined for review; malformed provider responses are quarantined; transient
failures use bounded backoff.

## Operating limits

- Results backfill: one provider page per 15-minute interval by default.
- Statistics backfill: one fixture request per 15-minute interval by default.
- The combined service can therefore make up to two scheduled provider requests
  per 15-minute interval, excluding bounded transport retries and pagination
  pages over time. Check the API plan's request quota before enabling both.
- Configure `OMEGAPLUS_RESULTS_BACKFILL_INTERVAL_SECONDS` and
  `OMEGAPLUS_STATISTICS_INTERVAL_SECONDS` only after quota review.
- Both lease durations default to 180 seconds.
- Timezone defaults to `Africa/Lagos`.
- Run exactly one replica. Lease coordination uses file-backed SQLite and is
  single-host only; it is not safe for multiple active replicas on separate hosts.
- Keep the volume attached across deployments. Do not use ephemeral filesystem
  paths for any of the three databases.

## What this worker does not do

- It does not assume every competition or season has historical coverage.
- A completed-results page may contain no completed matches; the cursor still
  advances after the page is successfully validated.
- A two-team statistics response does not guarantee every metric is present.
  Market-specific label builders must continue to reject missing or null metrics.
- It does not train, calibrate, promote, serve predictions, place bets or move money.
- Do not enable collection until provider rights, endpoint access, date range,
  persistent storage, the isolated service and monitoring have been verified.
