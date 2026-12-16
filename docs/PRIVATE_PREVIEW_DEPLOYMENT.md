# Private preview deployment

This is a deployment checklist for a first phone-accessible QA instance. It is
not production approval and does not authorize live forecasting or betting.

## Hosting configuration

Create a **new, isolated preview service for this repository**. Do not reuse an
existing OMEGAPLUS service until its repository, environment, database and
purpose have been positively verified. Do not attach this service to UCENO,
Family Roots, or another project's database.

Recommended Render web-service settings:

- Repository: `ukaeke-stack/omegaplus-hybrid-multimarket-engine`
- Branch: `feature/private-preview-access-control` (after this PR and its
  dependency stack have been reviewed and merged in order)
- Build command: `pip install .`
- Start command: `omegaplus-serve`
- Health-check path: `/api/v1/health`
- Bind address: `0.0.0.0` (the application refuses remote binds without both
  access credentials)
- Port: use the hosting platform's `PORT` variable; the application reads it
  when `OMEGAPLUS_PORT` is not set.

## Required secrets and storage

Set these as hosting-platform secret environment variables, not repository
files:

- `OMEGAPLUS_ACCESS_USER`
- `OMEGAPLUS_ACCESS_PASSWORD` (use a unique, high-entropy password)
- `OMEGAPLUS_PERFORMANCE_DB=/var/data/omegaplus-performance.sqlite`

Attach a persistent disk mounted at `/var/data` before the first deployment.
Without persistent storage, SQLite records can be lost when the service is
replaced or redeployed. A service with an ephemeral filesystem is not an
acceptable host for the append-only report and settlement ledger.

Use the platform's HTTPS endpoint. HTTP Basic authentication is only suitable
over TLS. Do not expose the service through plain HTTP or disable authentication
to make a preview link easier to open.

## Initial QA acceptance checks

1. Open the hosted URL on a phone. An unauthenticated request must receive
   HTTP 401 before either the page or API data is returned.
2. Sign in using the preview credentials.
3. Confirm `/api/v1/health` reports the database connected.
4. Confirm the empty state shows no fabricated reports or selections.
5. Restart/redeploy the service and confirm the same SQLite ledger remains
   present on the persistent disk.
6. Verify the application remains read-only: non-GET requests must be rejected.
7. Verify the system status continues to say research mode, forecast
   authorization not granted, production forecasting false and betting
   automation false.

Do not insert sample or synthetic fixtures into the hosted operational ledger
to make the screen look populated. The first displayed report must be generated
from real, rights-cleared source data and pass the existing provenance and
point-in-time eligibility checks.

## Current limitations

- The app's HTTP Basic layer protects the application routes. Hosting must
  provide HTTPS; the app does not terminate TLS itself.
- The built-in WSGI server is intended for a private QA preview, not a
  high-availability production deployment.
- A persistent disk protects the SQLite file across deploys, but it is not a
  substitute for backups, restore testing, monitoring or a production database
  operations plan.
- No provider is configured by this deployment. Forecast generation still
  requires authorized real source inputs and operator-supplied mappings.
- This checklist does not enable scheduled production forecasts, automated
  settlement, model promotion or betting automation.
