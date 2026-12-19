# Over 2.5 fixture run planning

## Purpose

`plan_fixture_runs` is a deterministic, operator-invoked planning boundary
between an already-ingested canonical fixture feed and prospective shadow
forecast execution. It does not create a cron job, background worker, network
request, forecast, model invocation, or wager.

## Required inputs

- Canonical Match v2 fixture records with timestamp-precision UTC kickoffs.
- A provider-status mapping for every fixture. Missing or unfamiliar status
  values fail closed.
- A source registry. The canonical record's source ID must be registered and
  acquisition enabled.
- Explicit current time, lookahead, maximum feed age and minimum lead time.

## Eligibility rules

Only fixtures marked scheduled/not-started and inside the configured future
window can be eligible. Started, live, completed, postponed, cancelled,
abandoned, stale, date-only, duplicate, unregistered and permission-disabled
fixtures are not eligible. The planner preserves a reason for every decision
and never repairs missing timestamps or chooses between duplicate records.

The planner checks acquisition permission only. It does not imply model-training
or commercial-use approval; those remain separate gates at the training and
distribution boundaries.

## Execution boundary

An eligible decision is a plan, not an instruction to fetch data or issue a
forecast. A separate operator-controlled executor must revalidate source
permissions, source freshness, model-artifact integrity, dataset integrity,
and that the fixture remains pre-kickoff immediately before issuing a shadow
forecast. No provider is activated by this module.

## Limitations

This is a pure planning function. It does not persist plan history, guarantee
cross-process idempotency, monitor schedule changes, or execute automatically.
A later operational service must add a durable run ledger and reconcile
postponements/reschedules before it can safely automate execution.
