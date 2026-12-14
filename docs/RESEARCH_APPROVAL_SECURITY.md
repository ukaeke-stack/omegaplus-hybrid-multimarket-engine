# Research approval authorization boundary

## Scope

The hypothesis registry records proposal and review lifecycle events. It enforces append-only history, valid state transitions, timestamp ordering, and the presence of an actor label and review note. It is a persistence component, not an authentication or authorization service.

## Actor labels are audit assertions

The `actor` value accepted by `record_review()` and `revoke_approval()` is caller-supplied audit text. Rejecting an empty value or the literal `system` does **not** prove that the caller is a human, identify the authenticated principal, or establish that the principal is permitted to approve or revoke a hypothesis.

Consequently:

- Do not describe registry events as authenticated human actions solely because an actor label is present.
- Do not expose registry write methods directly to untrusted clients or user-controlled job payloads.
- The application/service boundary must authenticate the caller and authorize the specific action before invoking a registry write.
- That trusted boundary must derive the audit actor from the authenticated principal, not accept an arbitrary actor string from the request body.
- Preserve the principal identifier and authorization decision in the surrounding security/audit system. The registry's actor field alone is insufficient evidence.

## Required service-boundary checks

Before calling `record_review()` or `revoke_approval()`, a trusted service must:

1. Resolve the caller from a verified authentication context.
2. Check the caller's permission for the requested action and the target hypothesis.
3. Validate any required separation-of-duties policy (for example, preventing an author from approving their own proposal, if that policy is adopted).
4. Derive the actor audit label from the verified principal.
5. Record the authorization outcome in a tamper-resistant audit trail appropriate to the deployment.
6. Call the registry only after all checks pass.

A direct Python call to the registry bypasses these service-boundary controls. `ResearchApprovalService` now provides a narrow application boundary: it resolves an opaque credential through an injected trusted adapter, checks separate review/revocation permissions, and derives the registry actor from the resolved principal. The repository still does not provide an identity provider, session verifier, target-specific policy engine, separation-of-duties enforcement, or tamper-resistant external audit sink. Those remain deployment responsibilities; a resolver that trusts caller-supplied actor strings would invalidate the boundary.

## Worker and result-acceptance boundary

A queued job's approval snapshot is data, not proof of current authorization. Workers must compare it with the exact current registry event. Revocation and expiry must be checked at the durable result-acceptance commit point, not only before computation. The research executor must remain computation-only; persistence and external effects belong to controlled components.

The atomic acceptance rule is:

- If revocation or expiry commits before result acceptance, reject the result.
- If a valid result acceptance commits first, preserve that accepted result as the canonical durable outcome; a later revocation does not rewrite history.
- A retry may replay only the exact previously accepted result for the same hypothesis and approval identity. Conflicting result payloads must fail closed.

## Explicit non-goals

This document does not authorize candidate mutation, experiment launch, model promotion, production activation, deployment, scheduling activation, or wagering. It does not claim that the executor is sandboxed. It does not turn an actor label into authenticated identity.
