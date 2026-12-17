# Phase 5 WP43 — Production Health Monitoring and Alerting

## Delivered

- Separate liveness and readiness probes. Liveness reports whether the process can answer; readiness requires a recent successful scheduler cycle.
- Readiness returns only aggregate status, observation time, last cycle time and bounded check names. It never returns account IDs, job payloads, tokens or exception messages.
- Alert evaluation for: no observed cycle, stale scheduler telemetry, repeated failed/partial cycles, repeated account-level failures and scheduler lock contention.
- Configurable thresholds and cooldown buckets with deterministic SHA-256 deduplication keys.
- SQLite alert event store with unique deduplication keys and update/delete guards.
- Alert cycle that snapshots aggregate health, evaluates rules and persists findings.

## Operational boundaries

- This is an application-level monitoring and alert-event foundation, not an externally reachable HTTP endpoint.
- No email, SMS, Slack, PagerDuty or other notifier is configured or called. Persisted events require a separately reviewed delivery adapter and operational credentials.
- Alert-event SQLite triggers provide application-level append-only behavior, not WORM retention.
- A production deployment still needs a process supervisor, private durable storage, backup/restore verification, external uptime monitoring, alert delivery, delivery-failure handling, dashboards and end-to-end tests.
- Liveness intentionally does not assert that the scheduler is healthy; readiness does. A stale or degraded scheduler may be alive but must not be considered ready.

## Validation

GitHub Actions Python CI is the validation source for this branch. No local test run or production deployment is claimed.
