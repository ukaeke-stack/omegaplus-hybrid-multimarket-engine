# Fail-closed shadow settlement

## Default behavior

`ShadowForecastLedger` now rejects the public `settle_fixture` and
`settle_from_match_record` entry points by default. A caller-provided outcome,
source label, or canonical `MatchRecord` is not proof of authenticated,
independent result evidence.

The verified settlement service re-verifies stored signed evidence, normalizes
provider fixture identities, checks source independence, reconciles full-time
scores, records the authorization audit event, and only then calls the ledger's
internal `_settle_from_verified_match_record` sink.

## Legacy/test-only behavior

`allow_unverified_settlement=True` explicitly opts a ledger into the old
unverified APIs. This exists for isolated legacy simulations and tests. It
must not be enabled in production, result publication, model evaluation, or
performance reporting paths.

## Security boundary

Python private methods are an application-level misuse guard, not a sandbox
against hostile code running in the same process. The verified settlement
service and its evidence-store/verifier configuration remain trusted
application components. Production deployments still need authenticated
configuration, protected signing keys, durable audit storage, and controlled
database access.
