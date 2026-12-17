# Phase 5 WP41 — Production scheduler deployment preflight

## Implemented

- Add a fail-closed preflight for a pre-provisioned scheduler storage directory.
- Require the directory to exist, be owned by the service user where supported, and have no group/other permission bits.
- Require separate lock and health SQLite files directly inside that storage root.
- Reject symlink path components, database path symlinks, non-regular database targets and paths outside the root.
- Enforce a configurable minimum free-space threshold.
- Verify that the service can create, write, fsync and remove a probe file.
- Return structured readiness checks and explicit operational limitations.

## What this does not prove

The check cannot reliably identify every network filesystem on every platform. A successful local write/fsync probe does not prove power-loss durability, backup integrity, restore readiness, encryption at rest or correct container-volume lifecycle. SQLite locking remains single-host only. Production must separately provision and test a private persistent local volume, backups/restores, encryption, service identity, process supervision, monitoring and alerting.

The preflight refuses to create a missing storage root; provisioning belongs to deployment automation and must be explicit. It does not start the scheduler or open database connections.
