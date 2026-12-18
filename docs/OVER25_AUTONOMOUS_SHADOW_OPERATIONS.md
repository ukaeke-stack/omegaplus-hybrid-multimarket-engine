# Over 2.5 autonomous shadow operations

## Scope

The operations layer is deterministic and operator-invoked. It does not run a
cron process, fetch fixtures/results, contact providers, or place wagers.
A caller supplies already-acquired fixture metadata and a forecast generated
from a verified research artifact and persisted verified dataset.

## Preflight and error policy

- The supplied source must pass the source registry's acquisition permission.
- The model lifecycle must be `research_only`; model and dataset integrity
  checks must have succeeded before the caller invokes the runner.
- Source observation time must be timezone-aware, not future-dated, and within
  the configured freshness limit.
- The existing shadow ledger enforces a strict pre-kickoff forecast timestamp
  and one forecast per fixture.
- Errors are classified into stable codes. Only timeout, rate limiting, and
  selected transient HTTP failures are retry candidates. Backoff is computed
  with a cap; this module does not sleep or retry automatically.
- Permission, schema/payload, stale-data and duplicate-forecast failures are
  non-retryable and are recorded as blocked events.

## Monitoring

The health evaluator emits alerts for stale successful runs, old pending
results and scoring-metric thresholds. Brier/log-loss drift is suppressed
until the configured minimum settled sample is reached. Thresholds are
operator-supplied and are not inferred from small samples.

## Integrity and operational limits

The SQLite event and alert tables reject updates/deletes but are not signed,
WORM, tamper-proof, or safe for multi-host concurrent writers. Back up and
externally protect the database. The shadow ledger's settlement publisher
label and URL remain caller assertions, not source-authority verification.
Only independently adjudicated outcomes should be passed to settlement.

No always-on scheduler, provider credentials, provider activation, live
acquisition, model promotion/deployment, or wagering is included.
