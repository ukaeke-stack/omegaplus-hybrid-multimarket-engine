# WP43.50 — Observation-to-contract recovery boundary

## Implemented

`ObservationContractProcessor` wraps a provider-specific, deterministic parser
and enforces a common safety boundary before the observation worker can
acknowledge captured evidence:

- Requires the exact raw captured bytes and verifies their SHA-256 digest.
- Requires approval and rights-review references plus explicit authorization
  validity bounds.
- Requires timezone-aware timestamps and checks that the observation time is
  inside the authorization interval.
- Requires the parsed canonical market to contain an authorized offer from
  the same provider that supplied the observation.
- Persists the canonical discovery snapshot and, when eligible, its durable
  training-dispatch queue entry before returning the stable contract ID.

The builder remains injected because provider payload formats differ. It must
be deterministic and side-effect-free. This module does not infer a market
from arbitrary JSON, approve providers, or make malformed evidence eligible.

## Recovery semantics

The observation ledger and market-discovery registry are separate SQLite
databases, so there is no cross-database atomic commit. If the registry commit
succeeds and the worker crashes before acknowledging the observation, the
observation is replayed. Deterministic contract identity and the registry's
unique queue key make that replay idempotent. The existing durable training
handoff reconciler subsequently accepts the queue snapshot into the training
inbox before acknowledging the producer queue.

This is at-least-once processing, not exactly-once execution.

## Regression coverage added

- Contract and eligible queue persistence.
- Identical processor replay.
- Raw-payload digest mismatch rejection.
- Authorization expiry and not-yet-valid rejection.
- Provider identity and authorization mismatch rejection.
- Simulated crash after registry commit and before observation acknowledgement,
  followed by restart/replay without duplicate contract or queue entry.

Tests are authored; CI verification is pending. No provider adapter, live
ingestion, training execution, model promotion, deployment, or wagering is
activated by this change.

## End-to-end recovery entrypoint

A bounded `run_recovery_cycle` coordinator now runs the observation processor
first and the durable training-handoff reconciler second. It returns separate
sanitized results for each stage. Repeated calls are safe after successful
completion, and the coordinator does not start training workers or execute
model training; it only places eligible work in the durable inbox.

Additional integration tests cover the full captured-observation → canonical
contract → producer queue → training inbox path and safe repetition after
success.
