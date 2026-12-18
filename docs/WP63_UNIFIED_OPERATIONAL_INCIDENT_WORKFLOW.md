# WP63 — Unified operational incident workflow

## Scope
Connects the existing deterministic retry-alert evaluator, append-only WP60/WP62
ledger, and WP61 escalation evaluator through one explicit coordinator.

## Workflow
1. Evaluate a WP58 retry-queue snapshot using configured alert thresholds.
2. Persist alert raise/update/resolve transitions in the durable ledger.
3. Read active incidents and calculate acknowledgement-age and unresolved-age
   escalation signals.
4. Expose a separate human recovery-review operation backed by the append-only
   recovery review ledger.

## Closure rules
- An acknowledgement never resolves an incident.
- A recovery review with decision "recovered" is an assessment, not a close command.
- An incident is resolved only when a later complete evaluation no longer emits
  that alert identity.
- Reappearing identities are raised as new lifecycle events after resolution.
- Identical evaluations remain idempotent.

## Boundaries
This coordinator performs no provider polling, network access, retry dispatch,
provider approval, feed activation, model activation, deployment, or wagering.
It does not send notifications or claim that an external operator was contacted.
The caller supplies a trusted snapshot and an aware UTC timestamp. Human recovery
reviews require reviewer identity, rationale, and evidence reference.

## Validation
End-to-end tests cover detection-to-ledger-to-escalation flow, recovery review
without premature closure, clean-evaluation resolution, recurrence, and
idempotent repeated evaluation.
