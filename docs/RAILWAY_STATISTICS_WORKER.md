# API-Football statistics worker deployment contract

This worker is a collector, not a prediction-serving process. Do not attach it to
the legacy Omegaplus application or its database. Deploy it only as a separate
service for `ukaeke-stack/omegaplus-hybrid-multimarket-engine`.

## Start command

```bash
omegaplus-statistics-worker
```

## Required persistent storage

Attach one persistent volume to this service and use paths on that volume:

- `OMEGAPLUS_MATCH_DB=/data/omegaplus-matches.sqlite`
- `OMEGAPLUS_STATISTICS_DB=/data/omegaplus-statistics.sqlite`
- `OMEGAPLUS_SCHEDULER_DB=/data/omegaplus-scheduler.sqlite`

The completed-match database must already contain canonical, completed
API-Football results. This worker does not discover fixtures or backfill match
results. A separate, reviewed results-ingestion process must populate that
database on the same host/volume before this worker can find work.

## Provider access and opt-in

Set these only after confirming that the API-Football subscription permits the
statistics endpoint and the intended historical storage/training use:

- `APIFOOTBALL_KEY`: secret; never put it in Git.
- `OMEGAPLUS_API_FOOTBALL_STATISTICS_ENABLED=true`: explicit collection opt-in.

The worker defaults to disabled when the opt-in variable is absent or false.
Missing credentials do not trigger network access. Authentication/permission
failures quarantine the provider until reviewed.

## Operating limits

- One fixture request per 15-minute scheduler interval by default.
- Set `OMEGAPLUS_STATISTICS_INTERVAL_SECONDS` to a positive interval only after
  checking the provider's request quota.
- `OMEGAPLUS_STATISTICS_LEASE_SECONDS` defaults to 180 seconds.
- `OMEGAPLUS_STATISTICS_TIMEZONE` defaults to `Africa/Lagos`.
- Run exactly one replica. Lease coordination uses file-backed SQLite and is
  single-host only; it is not safe for multiple active replicas on separate hosts.
- Keep the volume attached across deployments. Do not use ephemeral filesystem
  paths for any of the three databases.

## Current limitations

- No historical match-results importer is bundled into this worker. An empty
  match database means no statistics are collected.
- Historical coverage depends on the completed-result database, provider plan,
  competition/season availability and endpoint response completeness.
- A successful statistics import does not prove that every market metric is
  available for that fixture. Market-specific label builders must continue to
  reject missing or null metrics.
- The worker never trains, promotes, serves or places bets.
- Do not enable production collection until provider rights, API access,
  persistent storage, the separate service and monitoring have been verified.
