# Externally scheduled safety supervisor

The `omegaplus-safety-cycle` command runs exactly one safety worker cycle.
It requires an existing eligibility/outbox SQLite database and a stable worker
identifier:

```sh
omegaplus-safety-cycle --database /var/lib/omegaplus/eligibility.sqlite --worker-id safety-worker-01
```

An external scheduler must invoke it at the chosen interval and supervise
process exit status. Each invocation writes an `active` heartbeat before
processing one request, then an `idle` heartbeat with the result. A worker
exception triggers a best-effort `degraded` heartbeat and a non-zero exit.
If the database is unavailable, heartbeat persistence may also fail; the
original worker exception is preserved and the heartbeat failure is attached
as diagnostic context.

The command does not daemonize, sleep, self-schedule, retry an entire cycle,
send email/SMS/webhook alerts, or deploy itself. Configure external alerts for
non-zero exits and use the persisted heartbeat and queue-health summaries to
detect stale workers, expired leases, old unresolved requests, and dead
letters. Avoid overlapping invocations for the same worker identity unless
the scheduler's concurrency policy is explicitly configured; database leases
still prevent two workers from completing the same live request.

This supervisor is control-plane infrastructure only. It does not authorize
model serving, promotion, deployment, or wagering.
