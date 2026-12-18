# Durable Over 2.5 fixture run ledger

## What is persisted

The SQLite ledger stores deterministic plan snapshots, a content digest, and
append-only operational events. It supports reopening the same database after
a process restart. Replaying the exact same plan is idempotent.

## Execution claim boundary

Before a fixture can be claimed, the caller must provide the original eligible
plan decision and current canonical fixture record. The ledger rechecks:
fixture, competition, source and kickoff identity; timestamp precision;
current provider status; current feed freshness; future kickoff and minimum
lead time; and registered source acquisition permission.

A unique database constraint permits only one claim per fixture, including
concurrent callers using the same SQLite database. A changed kickoff,
competition, source, stale feed, postponed fixture or permission failure blocks
the claim.

## What a claim means

A claim is not a forecast. It is a durable, one-time authorization token for a
separate operator-controlled executor. That executor must independently verify
the model artifact digest and persisted dataset snapshot, verify the model
lifecycle remains research-only, confirm the fixture is still pre-kickoff,
and then record the forecast in the existing shadow ledger. This PR does not
implement that executor or silently retry failed execution.

## Security and operational limits

SQLite transactions and unique constraints provide local-database atomicity,
not distributed locking across separate database files or hosts. Triggers
block ordinary SQL updates/deletes but do not provide signed events, WORM
retention, tamper-proof backups, or trusted timestamps. The caller remains
responsible for protecting the database file and backup chain.

No provider calls, scheduler, model fitting, deployment, production promotion,
or wagering are introduced.
