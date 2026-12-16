# Phase 6 — Work Plan 35: Settlement Reconciliation Hardening

**Status:** Specification and defect triage; implementation not yet complete.
**Operating mode:** Paper-only. No bookmaker connection, live order placement, payout transfer, or production betting.

## Verified defect in the current paper ledger

The paper-order lifecycle supports a `partially_accepted` event and records its accepted stake. However, `PaperExecutionLedger.record_settlement` currently checks the original order result's status (`accepted`) before checking the latest lifecycle event. This makes the partial-acceptance path inconsistent: the lifecycle permits a partial fill, but settlement must reconcile the actually accepted portion rather than the original requested stake. The initial-settlement path also needs a single authoritative latest-event check so cancelled/rejected orders cannot be settled.

This is a code-review finding from the current Phase 6 branch; it is not yet fixed by this specification.

## Required implementation

1. Resolve the order's latest lifecycle event inside the same SQLite transaction used to append settlement.
2. Permit initial settlement only when the latest order event is `accepted` or `partially_accepted`; reject `rejected`, `cancelled`, and already terminal states.
3. For a partially accepted order, reconcile only the accepted stake recorded by the latest partial-acceptance event. Never treat the unfilled requested remainder as accepted exposure.
4. Preserve append-only semantics. A correction must reference the latest settlement ID, occur no earlier than that settlement, and append a new record without mutating the prior settlement.
5. Make settlement idempotency and collision checks cover the complete canonical settlement record.
6. Add regression tests for full acceptance, partial acceptance, cancellation before settlement, rejected orders, duplicate settlement IDs, correction chains, out-of-order events, and transaction rollback.
7. Keep payout and bankroll P&L calculation out of scope until each market has an explicit, reviewed payout/void/push contract. Do not infer bookmaker-specific settlement rules.
8. Keep source-signature verification separate: the current verifier is an injected protocol boundary and does not ship trusted provider keys or an authenticated trust store.

## Acceptance gates

- A partial fill can be settled only for its accepted amount; unfilled stake is never included.
- Cancelled and rejected orders cannot receive an initial settlement.
- Duplicate identical settlement retries are idempotent; conflicting reuse of a settlement ID is rejected.
- Corrections form a valid append-only chain and cannot point to an older/non-latest record.
- All relevant tests pass, including the full Python suite.
- No live execution capability or production authorization is introduced.

## Explicit non-goals

- No bookmaker API or account integration.
- No real-money order placement.
- No stake sizing advice.
- No automatic settlement-source trust or provider-key provisioning.
- No payout, profit, or bankroll performance claims.
