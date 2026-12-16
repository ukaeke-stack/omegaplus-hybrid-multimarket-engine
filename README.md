# OMEGAPLUS Hybrid Multi-Market Engine

OMEGAPLUS is an evidence-first football data, modelling, forecast-recording and performance platform. The repository contains a real Python application service, a responsive web interface, a persistent SQLite publication/settlement ledger, data-ingestion contracts and statistical model components.

The application does not seed demo fixtures or fabricate forecasts. Its interface reads published reports and verified settlement events from the configured SQLite ledger. When no real report exists, it displays an empty state.

## Run the application

Requires Python 3.11 or newer.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
omegaplus-serve
```

The service listens on `http://127.0.0.1:8080` by default. Open that address in a browser. The database defaults to `data/omegaplus-performance.sqlite`; set `OMEGAPLUS_PERFORMANCE_DB` to use another persistent SQLite path.

Configuration:
- `OMEGAPLUS_HOST`: bind address (defaults to loopback). A non-loopback bind fails closed unless both access credentials are configured; put the service behind HTTPS.
- `OMEGAPLUS_ACCESS_USER` and `OMEGAPLUS_ACCESS_PASSWORD`: paired HTTP Basic credentials for private QA. Set them as hosting-platform secrets; never commit them. Authentication protects the UI and every API route.
- `PORT`: hosting-platform port fallback when `OMEGAPLUS_PORT` is not set.
- `OMEGAPLUS_PORT`: HTTP port (defaults to `8080`).
- `OMEGAPLUS_PERFORMANCE_DB`: publication and settlement ledger path.

## Live application API

- `GET /api/v1/health` — service and database health.
- `GET /api/v1/status` — current research/authorization status and performance totals.
- `GET /api/v1/reports?limit=20` — actual published reports, newest first.
- `GET /api/v1/reports/{report_id}` — immutable report, selections and settlement history.
- `GET /api/v1/performance?date=YYYY-MM-DD` — daily settlement statistics.
- `GET /api/v1/performance?through=YYYY-MM-DD` — cumulative statistics through a Nigeria calendar date.

The application API is read-only. It never invents records or allows a browser request to modify the ledger.

## Publish an actual generated report

The report-publication command accepts JSON emitted by a real upstream prediction process and writes it to the immutable ledger before publishing the Markdown report:

```bash
python -m omegaplus_engine.reporting.daily_publication \
  --input generated/daily-report.json \
  --output published/daily-report.md \
  --ledger data/omegaplus-performance.sqlite
```

The JSON must include a unique report ID, Nigeria date, timezone-aware publication timestamp, source manifest, and actual selections with fixture identity, kickoff, market, confidence and source references. Missing provenance is rejected. The web application reads the same ledger after publication.

## Data and modelling

The engine includes canonical match ingestion, source manifests, quality audits, provider reconciliation, point-in-time observation storage, leakage-safe team-form features, expected-goals and Poisson/Dixon-Coles components, multi-market probability calculations, chronological validation infrastructure, research strategy evaluation and append-only forecast/performance ledgers.

The capture orchestration layer enforces explicit provider grants, but it does not create provider credentials or silently enable a source. Data adapters must be configured against sources whose collection, retention and modelling rights have been reviewed. A CSV parser or API response is not proof of rights or point-in-time availability.

## Current operational boundary

- The web application, HTTP API and persistent report/performance views are implemented.
- The daily forecast generator fits the existing research model on supplied point-in-time history, produces real fixture probabilities and publishes the report into the same immutable ledger used by the application.
- Verified result-settlement orchestration accepts independently sourced, reconciled result records.
- The generator is connected to report publication and the live application; it currently consumes operator-supplied CSV exports rather than a configured live provider feed.
- A durable, provider-neutral scheduled capture worker is implemented; it requires operator-supplied provider grants, endpoint mappings and environment credentials. Scheduled result polling and settlement orchestration remain to be implemented.
- Historical training coverage and strict WFD-eligible records remain insufficient; chronological validation and predictive accuracy are not established.
- Research-only Over 2.5 forecast generation and immutable publication are enabled when the operator supplies eligible, rights-reviewed history, upcoming fixtures and a fixed forecast timestamp. The output is explicitly unvalidated research, not calibrated confidence.
- Production forecasting authorization is not granted. Production forecasting, model promotion and betting automation remain disabled.

Do not interpret the presence of statistical model code or a running application as evidence that a model is trained, calibrated, accurate or approved for live use.

## Development and tests

```bash
pytest
```

The tests use isolated test fixtures to verify software behaviour. Test fixtures are not production data and are never loaded into the application's operational database.


## Generate and publish a real research forecast

The end-to-end `omegaplus-run-daily-report` command uses operator-supplied historical results, upcoming fixtures and a source-rights manifest. It fits the time-decayed venue-split Poisson/Dixon-Coles model strictly before the forecast timestamp, calculates Over 2.5 probabilities for eligible upcoming fixtures, and publishes the generated report into the same SQLite ledger used by the web application.

See [daily forecast generation](docs/DAILY_FORECAST_GENERATION.md) for the required CSV schemas, rights manifest, command and recovery behaviour. The generator fails closed when data provenance, point-in-time eligibility, competition history or team venue history is missing. Its output remains research-only and the probabilities are not calibrated confidence.


## Scheduled provider capture

The `omegaplus-capture-scheduler` command runs due provider jobs from an operator-reviewed JSON configuration, persists cadence and bounded retry state in SQLite, and appends raw observations to the existing observation ledger. See [scheduled provider capture](docs/SCHEDULED_PROVIDER_CAPTURE.md). It does not bundle or configure a real provider.

## Authorized live source capture

`omegaplus-capture` performs one real HTTPS capture using an explicitly reviewed provider grant, a hostname/redirect allowlist and an optional bearer token loaded from an environment variable. Raw response bytes and rights-grant references are stored in the append-only observation ledger. See [provider capture instructions](docs/MODEL_12_PROVIDER_NEUTRAL_CAPTURE_ORCHESTRATION.md). Provider-specific parsing and scheduled polling are still separate implementation tasks.


Captured provider payloads can be normalized with `omegaplus-normalize-capture` using an explicit JSON field map. This links raw append-only observations to the canonical historical/fixture CSV inputs used by the daily generator. It rejects observations without stored rights provenance and never guesses provider field names.
