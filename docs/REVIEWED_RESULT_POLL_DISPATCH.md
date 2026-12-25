# Reviewed prospective result-poll dispatch

`reviewed_poll_dispatch` is the first integration boundary between discovered
provider fixtures and the offline API-Football single-fixture poller.

## Safety behavior

- Dispatch is disabled unless the caller explicitly passes `enabled=True`.
- Each candidate must carry an exact provider ID and provider fixture ID.
- Only the latest explicitly approved entry in the append-only fixture-binding
  registry permits a poll. Unreviewed, rejected and revoked candidates are skipped.
- The approved canonical fixture ID is passed unchanged to the poller and stored
  with each poll attempt.
- Provider mismatches and duplicate discovery identities are not polled.
- Poller/ledger exceptions propagate. The dispatcher does not swallow failed
  evidence writes or claim work succeeded.
- No fuzzy matching, inferred binding, result settlement, training eligibility
  or result-publication timestamp is produced by this layer.

## Scheduler integration boundary

This function is a dispatch primitive, not a scheduled worker. A production
scheduler must still provide durable candidate discovery, distributed lease
ownership, lease-loss cancellation, bounded concurrency, restart recovery,
shutdown handling and an explicit configuration gate before calling it.
The dispatcher itself performs no network request while disabled.

The poll ledger's first observed completed state remains only an upper bound
on result availability. It is not a provider publication timestamp. Historical
backfill remains separate from prospective observation evidence.

## Tests

Tests use a temporary SQLite registry and a fake poller. They do not require
credentials or make provider requests. Live collection remains disabled by
default.
