# Phase 6 — Work Plan 35: Settlement Reconciliation Hardening

**Status:** COMPLETE — implementation, regression coverage, and latest-branch CI verified. The project owner explicitly waived the external independent-review gate because no reviewer is available. This is an owner-approved process waiver, not an independent review or security certification.
**Operating mode:** Paper-only. No bookmaker connection, live order placement, payout transfer, or production betting.

## Defect addressed

The paper-order lifecycle supports partial acceptance, but settlement previously relied on the original order status and could misrepresent the accepted amount. Settlement also needed to reject initial settlement after a rejected, cancelled, or terminal lifecycle event.

## Implemented changes

- Initial settlement is permitted only when the latest order event is `accepted` or `partially_accepted`; rejected, cancelled, and terminal orders fail closed.
- Partial settlements record only the accepted stake from the latest partial-acceptance event. Full acceptances record the original accepted stake.
- Corrections carry forward the accepted stake and must reference the latest settlement.
- Identical retries remain idempotent, including retries of an earlier settlement after a later correction. Reuse of a settlement ID with changed evidence is rejected.
- Legacy settlement rows created before `accepted_stake` was added are normalized from the immutable order record for retries and correction chains; no historical row is rewritten.
- Regression coverage includes partial-fill settlement and correction stake preservation, cancelled/rejected order rejection, settlement-ID collision, original-settlement retry after correction, and legacy-record compatibility.
- Settlement writes and lifecycle checks run within the SQLite write transaction. Settlement records remain append-only.

## Verification evidence

- Python CI run **#1856** passed on exact branch head `f04e8ecafe46ac0feebf739712af3fe0fe94ae5b`.
- The Python test and mobile prototype test jobs both completed successfully.
- The separate MODEL-12 chronological data-readiness audit was **skipped** and is not counted as a pass; it is not the WP35 settlement test suite.
- No independent review was recorded. The project owner explicitly accepted completion without an external reviewer. This waiver does not convert self-review into independent verification.

## Acceptance gates

- [x] Partial fills settle only the accepted amount.
- [x] Cancelled and rejected orders cannot receive an initial settlement.
- [x] Identical settlement retries are idempotent; conflicting settlement-ID reuse is rejected.
- [x] Corrections preserve accepted stake and must reference the latest settlement.
- [x] Legacy settlement records remain retryable and correctable without rewriting historical rows.
- [x] Latest-branch Python and mobile prototype CI passed.
- [x] No live execution capability or production betting authorization was introduced.
- [x] Owner-approved waiver recorded for unavailable independent review.

## Known boundaries and follow-up items

- If an order is partially accepted and then its unfilled remainder is cancelled, the current lifecycle treats the latest `cancelled` status as terminal and blocks initial settlement. A future lifecycle change should represent “partial fill with remainder cancelled” distinctly before supporting settlement of that filled portion. This is intentionally not silently inferred here.
- Source references are recorded but not authenticated by this ledger. Trusted provider keys and an authenticated trust store remain outside this work plan.
- Payout, profit, and bankroll P&L calculations remain out of scope until each market has an explicit, reviewed payout/void/push contract.
- WP35 completion applies to the implementation on its branch. PR #475 remains draft and unmerged; repository integration is a separate release action.

## Explicit non-goals

- No bookmaker API or account integration.
- No real-money order placement.
- No stake sizing advice.
- No automatic settlement-source trust or provider-key provisioning.
- No payout, profit, or bankroll performance claims.
