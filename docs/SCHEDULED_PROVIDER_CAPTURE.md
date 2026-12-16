# Scheduled provider capture worker

The repository now includes `omegaplus-capture-scheduler`, a durable worker that can be invoked by cron, systemd timers, Windows Task Scheduler or another external scheduler. It runs only jobs that are due, persists next-run/retry state in SQLite, uses bounded exponential retry backoff, and records successful raw responses in the existing append-only observation ledger.

The worker does not embed a provider, invent endpoint paths, create provider permissions, or store credentials. Each job must supply its actual provider endpoint, hostname allowlist, approval reference, rights-review reference, permitted purpose and grant validity window. A bearer token is referenced by environment-variable name only.

## Configuration

Create a JSON file outside source control, for example `config/capture-jobs.json`:

```json
{
  "jobs": [
    {
      "job_id": "fixtures-primary-feed",
      "provider": "YOUR_REVIEWED_PROVIDER_ID",
      "endpoint": "https://api.your-provider.example/v1/fixtures",
      "purpose": "fixtures",
      "allowed_hosts": ["api.your-provider.example"],
      "approval_reference": "YOUR_REAL_AGREEMENT_REVIEW_REFERENCE",
      "rights_review_reference": "YOUR_REAL_DATA_RIGHTS_REVIEW_REFERENCE",
      "valid_from_utc": "2026-12-16T00:00:00Z",
      "valid_until_utc": "2027-12-16T00:00:00Z",
      "interval_seconds": 1800,
      "bearer_token_env": "OMEGAPLUS_PROVIDER_TOKEN",
      "timeout_seconds": 20,
      "max_response_bytes": 5000000,
      "retry_base_seconds": 60,
      "retry_max_seconds": 3600
    }
  ]
}
```

All example values are placeholders. Replace them with actual reviewed provider details. Do not commit real agreements, API keys, or private provider URLs. The interval must be at least 60 seconds. The grant must cover the actual capture time.

Set the token in the service environment, not in the JSON file:

```bash
export OMEGAPLUS_PROVIDER_TOKEN='provided-out-of-band'
omegaplus-capture-scheduler \
  --config config/capture-jobs.json \
  --state data/capture-scheduler.sqlite \
  --ledger data/omegaplus-observations.sqlite
```

Invoke this command periodically using the host scheduler. Each invocation exits after checking the configured jobs; the SQLite state determines whether a job is due. A successful capture schedules the next run at the configured interval. A failure records a sanitized error class and retries with exponential backoff capped by `retry_max_seconds`.

## Operational guarantees and limits

- Scheduler state is durable across process restarts.
- Each job ID is unique within the configuration; job cadence and consecutive failures are tracked independently.
- Credentials are loaded from the process environment and never written to scheduler state or observation metadata.
- The underlying capture adapter still enforces HTTPS, exact host allowlists, redirect restrictions, standard port, bounded response size and grant validity.
- The raw observation ledger remains the source of truth for captured response bytes, source identity, retrieval timestamp, hash and rights references.
- A capture and scheduler-state update span two SQLite databases; a process crash between those commits can cause a retry of a capture slot. Consumers must continue to deduplicate by provider record identity and payload fingerprint.
- The worker does not normalize provider JSON, decide whether fixtures are valid, create historical training data, generate forecasts or settle results. Use the explicit mapping normalizer and daily generator only after reviewing the provider's schema and rights.
- No provider is configured by this repository change. The sample configuration is documentation only, not a real feed.
