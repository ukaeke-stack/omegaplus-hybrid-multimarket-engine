# WP56 — Leased, bounded evidence retry worker

## Delivered
- A separate durable SQLite worker ledger tracks lease ownership, expiry, attempt count, terminal state and append-only attempt events.
- Claims use `BEGIN IMMEDIATE`; competing workers cannot hold the same retry-event lease concurrently.
- Expired leases can be reclaimed and are explicitly audited.
- The worker rechecks the latest candidate decision, explicit live-capture eligibility, evidence freshness and registered URL immediately before invoking the injected dispatcher.
- Dispatch is injected. No HTTP client, provider credentials, automatic polling or live network access is supplied by this worker.
- Attempts are bounded. Provider permission failures, changed/invalid evidence and worker/persistence errors fail closed and require review. Retry scheduling remains controlled by the existing evidence registry.
- Audit records contain only safe reason codes; exception text, response bodies and credentials are not stored.

## Boundaries
This worker verifies provider documentation/terms evidence only. It does not approve data rights, activate a market-data provider, start model training, deploy a model, or place wagers. Public accessibility is not permission to ingest or train on provider data.

## Validation
Unit tests use synthetic SQLite records and injected fake dispatchers. No live provider endpoint is contacted.
