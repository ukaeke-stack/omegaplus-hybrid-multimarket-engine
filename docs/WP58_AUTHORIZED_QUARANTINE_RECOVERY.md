# WP58 — Authorized provider quarantine recovery

## Change
Provider quarantine is a durable stop state. Clearing it now requires an injected reviewer authorization callback; a reviewer name and free-form reason alone are not treated as proof of authorization. If no authorizer is configured, recovery fails closed with `PermissionError`.

The callback is the integration boundary for the deployment identity and role system. Production must wire it to a trusted authentication/authorization source; this in-process callback is not itself an identity provider.

## Verification
Tests cover missing authorization, rejected reviewer identity, persistence of quarantine after constructing a new registry instance, and successful authorized recovery with an append-only audit event recording reviewer and reason.

No live provider, identity provider, or production deployment is exercised.
