# MODEL-12 provider capture and orchestration

## Implemented capture path

The capture layer now includes a real standard-library HTTPS client:

- `UrllibCaptureProvider` performs bounded HTTPS GET requests.
- Optional bearer credentials are read from a named environment variable at request time and are never written to the observation ledger.
- The provider enforces an exact hostname allowlist, standard HTTPS port, response-size ceiling and a redirect handler that blocks host changes, HTTP downgrade and non-standard ports.
- Sensitive credential-like query parameters are rejected; credentials must be supplied through environment-backed headers.
- Raw response bytes, HTTP status, safe response headers, ETag/Last-Modified revision, retrieval time, SHA-256 and explicit rights-grant references are appended to `ObservationLedger`.
- Provider host allowlists must exactly match the `ProviderCaptureGrant` registered with the orchestrator.

The `omegaplus-capture` CLI performs one authorized capture request. It does not infer provider approval. A real operator-reviewed grant is mandatory for each configured provider/purpose/host scope.

## One-shot capture

After installing the package, set the token in the process environment (when the provider requires one), then run:

```bash
export OMEGAPLUS_FEED_TOKEN='your-provider-token'
omegaplus-capture \
  --provider licensed-fixture-feed \
  --endpoint https://api.provider.example/v1/fixtures \
  --source-record-id fixtures-2026-12-16-run-01 \
  --purpose fixtures \
  --allowed-host api.provider.example \
  --approval-reference provider-agreement-review-01 \
  --rights-review-reference data-rights-review-01 \
  --valid-from-utc 2026-12-16T06:00:00Z \
  --valid-until-utc 2026-12-16T12:00:00Z \
  --bearer-token-env OMEGAPLUS_FEED_TOKEN \
  --ledger data/omegaplus-observations.sqlite
```

Replace the example provider hostname, references, validity window and source record ID with values from an actual reviewed provider agreement. Never put the bearer token in command-line arguments, source files, endpoint query parameters or report manifests. Do not use placeholder references as evidence of approval.

The command captures one response only. Scheduling, provider-specific response parsing and normalization into the daily generator's canonical fixture CSV remain separate steps.

## Capture authorization

A `ProviderCaptureGrant` requires provider name, approval and rights-review reference identifiers, allowed hosts, permitted purposes and a bounded validity window. The orchestrator checks the grant before calling the provider. The provider additionally restricts redirects to the exact host allowlist. These reference identifiers are audit pointers only: the code cannot inspect or prove the underlying contract. The operator must verify collection, retention, redistribution and modelling rights before registration.

## Boundaries

- The adapter captures raw provider responses; it does not claim that the payload is a valid fixture/result dataset.
- No provider account, API key, agreement or provider endpoint is bundled.
- A durable scheduled capture worker is implemented in `omegaplus-capture-scheduler`; see [scheduled provider capture](SCHEDULED_PROVIDER_CAPTURE.md). It runs due jobs when invoked by an external OS scheduler. No provider configuration is bundled.
- Captured payloads must be parsed by a reviewed provider-specific adapter before use by the forecast generator.
- This capture system does not establish historical point-in-time availability, WFD eligibility, model validation, predictive accuracy, forecasting authorization or production readiness.


## Normalize a captured JSON feed

After capture, use `omegaplus-normalize-capture` to convert the raw observation into the exact canonical CSV schema consumed by the forecast generator. The provider's JSON field paths must be supplied explicitly; the normalizer does not guess field names.

Example fixture mapping:

```json
{
  "records_path": "data.matches",
  "fields": {
    "fixture_id": "id",
    "kickoff_utc": "utcDate",
    "competition": "competition.name",
    "home_team": "homeTeam.name",
    "away_team": "awayTeam.name",
    "status": "status"
  }
}
```

Example:

```bash
omegaplus-normalize-capture \
  --ledger data/omegaplus-observations.sqlite \
  --observation-id 17 \
  --kind fixtures \
  --mapping config/provider-fixture-map.json \
  --output data/authorized-upcoming-fixtures.csv
```

For historical results, use `--kind history` and provide explicit `home_goals` and `away_goals` JSON paths in the mapping. The output uses the canonical historical-results CSV schema documented in [daily forecast generation](DAILY_FORECAST_GENERATION.md).

The normalizer verifies the stored payload SHA-256, successful HTTP status and authorization provenance before parsing. Retrieval time and provider identity come from the observation ledger rather than provider-supplied fields. Duplicate fixture IDs across selected observations are rejected. Output replacement is atomic and cannot overwrite the source ledger or mapping file.
