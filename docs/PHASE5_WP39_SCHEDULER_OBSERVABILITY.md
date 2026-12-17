# Phase 5 WP39 — Scheduler observability and health reporting

## Implemented

- Add an append-only SQLite event store for scheduler operational telemetry.
- Record aggregate cycle completion, fatal cycle failures and singleton-lock contention.
- Persist only timestamps, durations, aggregate tenant counts, dispatch counts and stable error codes. No tenant identifiers, job payloads, bearer tokens or exception messages are recorded.
- Derive health snapshots with `unknown`, `healthy`, `degraded` and `stale` states.
- Report rolling-window cycle totals, partial/fatal failures, lock contention, account failures, jobs dispatched, last cycle/success and consecutive failed cycles.
- Protect event rows against update/delete through SQLite triggers.

## Operational boundaries

This store is a local telemetry primitive, not a metrics exporter or alerting system. It does not configure dashboards, paging, log shipping, retention or production monitoring. SQLite triggers provide application-level append-only behavior, not WORM storage or tamper-proof audit retention. Production should export aggregates to an independently controlled monitoring system and alert on stale/degraded status.

The health snapshot reports `unknown` when no cycle has been recorded in the selected window. A cycle with tenant-level failures is degraded even if other tenants succeeded. Lock contention is counted separately and does not by itself mark a completed scheduler cycle as failed.


## Composition example

The production composition root can opt into both controls using one local private runtime directory:

```python
from omegaplus_engine.data.scheduler_cycle_lock import SchedulerCycleLock
from omegaplus_engine.data.scheduler_observability import SchedulerHealthStore
from omegaplus_engine.data.tenant_scheduler_runner import TenantSchedulerRunner

runner = TenantSchedulerRunner(
    trusted_directory,
    schedule_router,
    queue_router,
    cycle_lock=SchedulerCycleLock("/var/lib/omegaplus/scheduler-cycle.sqlite3"),
    health_store=SchedulerHealthStore("/var/lib/omegaplus/scheduler-health.sqlite3"),
)
```

All local scheduler processes must share the same cycle-lock file. The health store should be on a private persistent volume and exported/monitored separately. The example is configuration guidance only; this PR does not create the directory, process supervisor or service deployment.
