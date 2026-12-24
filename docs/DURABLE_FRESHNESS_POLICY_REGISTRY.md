# Durable source-specific freshness policy registry

## Purpose

The freshness policy model binds one source, operation and exact scope to a versioned threshold and supporting evidence. The SQLite store persists those policy definitions. It does not collect observations, contact providers, inspect workers, assign defaults, or make service-level guarantees.

## Registration and identity

A policy is identified by `policy_id` and positive integer `version`. Replaying the same identity/version with identical canonical policy content is idempotent. Reusing that identity/version with different content fails. A changed threshold or evidence basis requires a new version.

Rows are append-only. Update and delete statements are rejected by SQLite triggers. The recorded registration timestamp is the caller-supplied registration time, normalized to UTC; it is not represented as an independent database commit timestamp.

## Resolution

Resolution requires an exact match on source, operation, scope and validity window. There is no global default, partial-scope match or provider fallback. No match or multiple active matches fails closed. A provisional policy remains explicitly provisional; the store does not approve policies or interpret evidence references.

## Storage modes

Writable mode initializes the schema and permits append-only registration. Read-only mode requires an existing file-backed database, uses SQLite URI read-only mode, and does not create a missing file or schema. The current store is intended for local/single-process SQLite operation; it is not a multi-instance production database service.

## Operational boundary

The policy store does not contain health observations. It cannot establish provider connectivity, worker liveness, ingestion completeness, result availability or prediction readiness. Those conclusions require separate authoritative observations with explicit provenance and timestamps.
