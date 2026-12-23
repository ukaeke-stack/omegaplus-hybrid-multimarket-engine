# Deployment runtime contract

## Current scope

The package provides a small WSGI HTTP runtime so deployment packaging and process
startup can be tested without adding a framework dependency. It is not a prediction
service and must not be described as production model serving.

## Start command

Install the package and run:

```sh
python -m pip install .
omegaplus-serve
```

The server binds to `OMEGAPLUS_HOST` (default `0.0.0.0`) and `PORT` (default
`8000`). The hosting platform should supply its assigned `PORT`.

## Required secrets

Configure these as hosting-platform secrets, never as committed repository values:

- `OMEGAPLUS_ACCESS_USER`
- `OMEGAPLUS_ACCESS_PASSWORD`

The process refuses to start if either is absent, if the username is outside 2–64
characters, or if the password is outside 14–1024 characters. Use a randomly
generated, unique password rather than a memorable phrase. Restrict access to the
hosting service. Basic authentication must be carried only over HTTPS; terminate
TLS at the hosting platform and ensure its proxy-to-application trust boundary is
configured correctly. The built-in WSGI server does not itself provide TLS.

## Health checks

- `GET /healthz`
- `GET /api/v1/health`

Both are intentionally unauthenticated so the platform can probe process health.
They report process status separately from prediction readiness. A healthy process
currently reports `readiness: not_ready` and `prediction_serving: false`.

## Prediction route

`GET /api/v1/predictions` requires authentication but returns HTTP 503 until a
market model, prediction contract, and ledger have passed the documented release
gates. This is deliberate fail-closed behavior, not a temporary success response.

## Not yet implemented

- Provider ingestion and API-Football adapter.
- Persistent canonical match store and prediction ledger.
- Model loading, market routing, and prediction response schema.
- Rate limiting, structured operational logging, metrics, and backup/restore wiring.
- Deployment-specific configuration and end-to-end hosted smoke tests.

Do not deploy this runtime as a live prediction product until those requirements and
the research release gates are satisfied.
