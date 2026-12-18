# MODEL-49 — Isolated SQLite backup and restore drill

## Scope

Adds a hermetic test of the durable integrity-audit database backup path. The
test creates synthetic audit events in a temporary SQLite database, creates a
consistent backup with SQLite's online backup API, records and verifies the
backup bytes using MODEL-48 content-integrity evidence, restores those bytes to
a second temporary database, and verifies the restored hash chain and exact
entries against the source ledger.

## What this demonstrates

- The tested audit-store schema and rows can be copied through SQLite's backup
  API in an isolated test environment.
- The resulting artifact bytes match their MODEL-48 digest receipt.
- The restored store can be reopened and its audit chain verifies.
- The restored entries and chain head exactly match the source ledger.

## Limits

This is a synthetic local test, not a production backup, cloud-retention, or
disaster-recovery certification. It does not exercise production-sized data,
live application traffic, encryption, off-host retention, KMS/HSM signing,
filesystem permissions, backup scheduling, restore-time objectives, or recovery
of the separate shadow-settlement database. Production restore drills must use
approved backup artifacts, isolated infrastructure, production-compatible
SQLite/runtime versions, and independently retained signed checkpoint anchors.

No production database is accessed or modified. No model promotion, deployment,
provider permission change, or wagering is performed.
