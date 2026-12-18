# Verified dataset promotion gateway

## Scope

`build_verified_training_snapshot` is a fail-closed boundary between canonical ingestion/reconciliation and downstream model-training code. It returns an immutable in-memory snapshot and a deterministic SHA-256 content digest. It does not persist datasets, train models, or deploy models.

## Mandatory gates

- Non-empty canonical v2 records.
- Reconciliation report is clean: no missing/extra fixtures, score/kickoff conflicts, duplicate keys or duplicate-source identities.
- No uncomparable date-only reconciliation groups.
- Exact agreement between the records' source set and the reconciled source set.
- Every source exists in the registry, is acquisition-enabled, and has separate model-training approval.
- No duplicate provider match IDs.
- Every record has timestamp precision and a timezone-aware kickoff.
- Snapshot records are deterministically ordered and hashed.

A single unresolved discrepancy blocks the entire batch. This is deliberately conservative. The current implementation does not yet consume adjudication decisions to selectively clear individual discrepancy keys; that integration must be built and tested before resolved conflicts can be promoted.

## Important boundaries

Acquisition permission is not training permission. Commercial permission remains separate and is not implied by this gateway. The gate does not establish that a provider's licence is valid; the registry's approvals must be backed by documented review outside this code.

The output is an in-memory snapshot only. A future persistence layer must atomically store the records and a manifest containing this digest, source IDs, reconciliation report identity, evidence/decision references, code version and approval provenance. No model-fitting function should bypass this gateway.
