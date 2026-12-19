# Lease-guarded shadow execution

The shadow executor accepts an optional `lease_guard` callback. A scheduler
holding a `ShadowScheduleLeaseStore` lease should pass a callback that renews
(or otherwise validates) the exact scheduler ID, owner ID and fencing token
against a trusted current UTC clock.

The executor calls this guard:
- on entry, before reading execution state;
- before replaying a previously committed forecast into the operations journal;
- immediately before committing a new forecast and execution receipt;
- immediately before writing the corresponding operations journal event.

If the lease is expired, replaced or unavailable, the guard must raise and the
executor stops before the next side effect. The caller must not swallow that
exception or continue with the old fencing token.

## Boundaries

- The callback is optional for backward-compatible manual operator execution.
  Automated/supervised callers must provide it.
- Checks are immediately before each side effect, not an atomic transaction
  spanning the shadow ledger and operations journal. A lease can be lost after
  a check; the two SQLite stores are not a distributed transaction.
- SQLite lease coordination is local to processes sharing one database file.
  Do not use this for multi-host active-active workers.
- This change does not start a worker, scheduler, provider poller, or cron job.
- No provider is activated; no model is promoted or deployed; no wagering occurs.
