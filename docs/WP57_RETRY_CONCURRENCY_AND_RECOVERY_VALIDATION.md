# WP57 — Retry concurrency and operational recovery validation

## Scope
Validate the durable lease worker implemented on the provider candidate registry. The registry's atomic `BEGIN IMMEDIATE` claim is the single source of truth; no second worker/lease implementation is maintained.

## Changes
- Corrected lease event classification: a previous `released` or `worker_error` event starts a new claim, while only an actually expired active lease is marked `reclaimed`.
- Treat lease expiry as an exclusive boundary; a worker cannot finish at or after its expiry timestamp.
- A retry whose registered evidence URL no longer matches the candidate is now durably blocked rather than remaining perpetually due.
- Added concurrent two-worker claim coverage using independent registry instances against one SQLite database.
- Added process-restart recovery coverage, maximum-attempt exhaustion coverage, exception sanitization coverage, and normal retry-after-worker-error coverage.

## Safety properties
- At most one worker receives a valid lease for a given due retry at a time.
- Expired leases are reclaimable after restart; stale owners cannot finish a reclaimed lease.
- Dispatch exceptions are recorded by safe exception class only; exception messages are not persisted or returned.
- Permission, capability and evidence-freshness gates remain enforced within the claim transaction.
- Retry exhaustion and evidence/permission mismatches fail closed.

## Boundaries
Tests use synthetic SQLite data and injected dispatch callbacks. They do not contact provider endpoints, establish data rights, enable a feed, activate a model, deploy a model, or place wagers.

## Validation status
GitHub Actions status must be checked for the final commit before treating these tests as passed.
