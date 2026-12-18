# WP61 — Alert escalation and acknowledgement expiry

## Scope
Adds a pure escalation evaluator over active records returned by the WP60 alert
ledger. It identifies unacknowledged alerts past an acknowledgement deadline,
acknowledgements older than a configured validity window, and incidents that
remain unresolved beyond a critical-age threshold.

## Behaviour
- Default acknowledgement deadline: 30 minutes.
- Default unresolved critical threshold: 4 hours.
- Default acknowledgement validity window: 24 hours.
- Thresholds are explicit, validated positive integer seconds and can be
  overridden by the caller.
- A future-dated record is treated as age zero, not as negative elapsed time.
- Expired acknowledgement is an escalation signal only. It does not delete,
  revoke or invalidate the human acknowledgement in the audit ledger.
- An escalation signal does not resolve, suppress, or modify the underlying alert.

## Safety boundaries
The evaluator performs no I/O and changes no alert, provider, retry, approval,
feed, model, deployment, or wagering state. It emits only bounded identifiers,
timestamps-derived ages, and escalation codes; it does not expose acknowledgement
reasons or evidence references.

## Validation
Tests cover warning/critical age thresholds, acknowledgement expiry, fresh
acknowledgements, future timestamps, malformed records, invalid thresholds,
and input immutability.
