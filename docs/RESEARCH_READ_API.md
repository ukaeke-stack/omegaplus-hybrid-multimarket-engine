# OMEGAPLUS research read API

The WSGI service exposes an authenticated, read-only view of the append-only
SQLite publication ledger. It does not expose forecast generation, report
publication, settlement writes, model promotion, or betting actions.

## Local run

Install the package and dependencies, then configure credentials and a database:

```bash
pip install -e ".[dev]"
export OMEGAPLUS_ACCESS_USER="reader"
export OMEGAPLUS_ACCESS_PASSWORD="use-a-long-unique-secret"
export OMEGAPLUS_PERFORMANCE_DB="./data/omegaplus-performance.sqlite"
export OMEGAPLUS_HOST="127.0.0.1"
omegaplus-serve
```

Open `http://127.0.0.1:8000/`. The browser will request HTTP Basic
authentication for protected routes. Do not use the example credentials in a
shared environment.

## Routes

- `GET /api/v1/health` — unauthenticated liveness only.
- `GET /api/v1/status` — authenticated research-only status and market allowlist.
- `GET /api/v1/reports?limit=50` — authenticated report summaries; limit 1–100.
- `GET /api/v1/reports/{report_id}` — authenticated immutable report details and settlement events.
- `GET /api/v1/performance?date=YYYY-MM-DD` — daily and cumulative WAT performance.
- `GET /api/v1/performance?through=YYYY-MM-DD` — cumulative performance through a WAT date.

All routes except health are protected by HTTP Basic authentication. Responses set
no-store caching, nosniff, referrer, and restrictive content-security headers.
The mobile prototype calls only the read routes and labels raw model probabilities
as uncalibrated research values.

## Remote deployment constraints

For a remote bind, set `OMEGAPLUS_HOST=0.0.0.0`, provide non-empty access
credentials, and set `OMEGAPLUS_PERFORMANCE_DB` to a file under
`/var/data/` on a mounted persistent disk. The process exits rather than
starting with an in-memory or non-persistent remote database. Put the service
behind HTTPS; do not expose Basic authentication over plain HTTP.

The Render blueprint in `render.yaml` provisions paid resources. Creating those
resources and deploying remains a separate operator-approved step. No provider
feeds, historical data, fixtures, or model validation evidence are included by
this API implementation.
