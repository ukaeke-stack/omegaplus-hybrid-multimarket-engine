# Phase 6 — Work Plan 35: Settlement Reconciliation Hardening

**Status:** Implementation committed; baseline CI passed before follow-up compatibility hardening; latest changes await CI verification and independent review.
**Operating mode:** Paper-only. No bookmaker connection, live order placement, payout transfer, or production betting.

## Verified defect in the current paper ledger

The paper-order lifecycle supports a `partially_accepted` event and records its accepted stake. However, `PaperExecutionLedger.record_settlement` currently checks the original order result's status (`accepted`) before checking the latest lifecycle event. This makes the partial-acceptance path inconsistent: the lifecycle permits a partial fill, but settlement must reconcile the actually accepted portion rather than the original requested stake. The initial-settlement path also needs a single authoritative latest-event check so cancelled/rejected orders cannot be settled.

The defect has been addressed in the current work branch. Settlement now reads the latest lifecycle event inside the settlement transaction and records the accepted stake on the immutable settlement record.

## Implemented changes

- Initial settlement is permitted only when the latest order event is `accepted` or `partially_accepted`; rejected, cancelled, and terminal orders fail closed.
- Partial settlements record only the accepted stake from the latest partial-acceptance event. Full acceptances record the original accepted stake.
- Corrections carry forward the original accepted stake and must reference the latest settlement.
- Identical retries remain idempotent, including retries of an earlier settlement after a later correction. Reuse of a settlement ID with changed evidence is rejected.
- Legacy settlement rows created before `accepted_stake` was added are normalized from the immutable order record for retries and correction chains; no historical row is rewritten.
- Added regression coverage for partial-fill settlement, correction stake preservation, cancelled/rejected order rejection, settlement-ID collision, and retry idempotency.

## Remaining verification

1. Resolve the order's latest lifecycle event inside the same SQLite transaction used to append settlement. **Implemented.**
2. Permit initial settlement only when the latest order event is `accepted` or `partially_accepted`; reject `rejected`, `cancelled`, and already terminal states. **Implemented.**
3. For a partially accepted order, reconcile only the accepted stake recorded by the latest partial-acceptance event. Never treat the unfilled requested remainder as accepted exposure. **Implemented.**
4. Preserve append-only semantics. A correction must reference the latest settlement ID, occur no earlier than that settlement, and append a new record without mutating the prior settlement. **Existing behavior retained and covered.**
5. Make settlement idempotency and collision checks cover the complete canonical settlement record. **Implemented.**
6. Add regression tests for full acceptance, partial acceptance, cancellation before settlement, rejected orders, duplicate settlement IDs, correction chains, out-of-order events, and transaction rollback. **Partial/rejected/cancelled/collision/retry and legacy-record regression tests added. The pre-hardening baseline passed Python and mobile prototype CI in run #1840 on 2026-12-17; the follow-up compatibility changes have no CI run yet.**
7. Keep payout and bankroll P&L calculation out of scope until each market has an explicit, reviewed payout/void/push contract. Do not infer bookmaker-specific settlement rules.
8. Keep source-signature verification separate: the current verifier is an injected protocol boundary and does not ship trusted provider keys or an authenticated trust store.

## Acceptance gates

- A partial fill can be settled only for its accepted amount; unfilled stake is never included.
- Cancelled and rejected orders cannot receive an initial settlement.
- Duplicate identical settlement retries are idempotent; conflicting reuse of a settlement ID is rejected.
- Corrections form a valid append-only chain and cannot point to an older/non-latest record.
- All relevant tests pass, including the full Python suite, against the latest branch head.
- No live execution capability or production authorization is introduced.

## Explicit non-goals

- No bookmaker API or account integration.
- No real-money order placement.
- No stake sizing advice.
- No automatic settlement-source trust or provider-key provisioning.
- No payout, profit, or bankroll performance claims.
