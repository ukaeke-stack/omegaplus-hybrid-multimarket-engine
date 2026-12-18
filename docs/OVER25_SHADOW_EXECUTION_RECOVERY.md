# Reliable Over 2.5 shadow execution recovery

This change closes the crash gap between recording a prospective forecast and
recording its operational success event.

## Atomic forecast receipt

The shadow ledger now stores `shadow_forecasts` and
`shadow_execution_receipts` in the same SQLite database. A single
`BEGIN IMMEDIATE` transaction inserts both records. The receipt binds:

- durable fixture claim ID and fixture fingerprint;
- fixture and competition identity, source ID and kickoff;
- run ID and attempt number;
- Over 2.5 probability;
- model and verified dataset SHA-256 digests;
- issuance timestamp and forecast ID.

The receipt table has update/delete rejection triggers. Replaying the same
claim with the same execution fingerprint returns the original receipt.
Reusing that claim with different execution inputs is rejected. A unique
fixture constraint continues to prevent a second forecast for the same match.

## Idempotent operations journal

The operations journal adds a stable event key table. `record_once` inserts
the success event and its key in one transaction. A replay with identical
event content returns the original event ID; reuse of the key with different
content is rejected.

## Recovery behavior

1. Executor validates the durable claim and exact fixture fingerprint.
2. If a receipt already exists, it does not recalculate or issue another
   forecast. It replays the same journal event under the same stable key and
   returns the original forecast receipt.
3. If no receipt exists, it verifies the model and dataset as before, computes
   the probability, and atomically commits the forecast plus receipt.
4. It then writes the idempotent operations event. If this last step fails,
   a later invocation recovers from the receipt without duplicating the
   forecast or creating a second success event.

The forecast and receipt share one database transaction. The operations
journal remains a separate database, so it is repaired by replay rather than
by a distributed transaction.

## Boundaries

- Still operator-invoked; no scheduler, background worker or provider polling.
- No production deployment, model promotion, automatic result adjudication,
  wagering or bet placement.
- Model lifecycle remains research-only.
- SQLite append-only triggers and SHA-256 fingerprints are not signed WORM
  storage, trusted timestamps or distributed consensus.
- A recovery replay requires the same durable claim and fixture identity.
  It only repairs the operational event for an already committed forecast.
- Tests cover the simulated interruption after the atomic forecast/receipt
  commit and before the journal write. They are not claimed as passing until
  CI or a local test run is observed.
