# WP56 — Concurrency-safe persistent evidence retry worker

## Implemented

- Added an append-only SQLite lease event ledger for claims, expired-lease reclamation, completion, release, blocking, and worker errors.
- Claims use `BEGIN IMMEDIATE` and a fresh query of the latest due retry, so concurrent SQLite workers cannot claim the same retry simultaneously.
- Each lease has a random ownership token, owner identifier, and expiry. Tokens are returned only to the claiming worker and are excluded from history output.
- Expired leases can be reclaimed; reclamation is auditable.
- Before a lease is issued, the worker rechecks the latest explicit rights approval, its validity window, provider live-capture capability claims, exact registered evidence URL, and both evidence freshness checks.
- Failed authorization, capability, changed-evidence, or freshness gates append a blocking retry event. No dispatch occurs.
- Dispatch is supplied as an injected callback. The registry has no default HTTP client and does not contact a provider by itself.
- Attempts are bounded across the provider/evidence pair. The default ceiling is five claims; reaching it appends a terminal blocked retry event.
- Finishing a lease requires the matching owner and token and rejects expired or superseded leases.
- Worker errors store only the exception class, never exception messages, response bodies, credentials, or headers.

## Worker flow

1. Claim one due retry transactionally.
2. Revalidate the current rights and evidence gates.
3. Invoke the injected dispatch callback for that provider and registered evidence URL.
4. Persist the verification and retry result through WP53/WP55.
5. Close the lease as completed, released for a scheduled retry, blocked, or worker_error.

## Validation boundary

Tests use temporary SQLite databases and injected fake dispatch functions. No real provider is contacted. This worker verifies provider evidence only; it does not activate provider polling, authorize model training, deploy models, or place wagers.
