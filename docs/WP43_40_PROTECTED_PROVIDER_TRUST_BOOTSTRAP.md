# WP43.40 — Protected managed provider-trust bootstrap

## Added

- `provider_trust_bootstrap.py` loads the managed provider-trust runtime from an explicit, versioned JSON configuration file.
- Configuration must contain exactly the documented schema fields: schema version, pinned provider/signing-root store IDs, two bootstrap file paths, and two database paths.
- Config and bootstrap inputs must be absolute regular files, must not be symlinks, and must not be group- or world-writable.
- Database paths must be absolute, durable SQLite paths with an existing parent directory; provider and signing-root databases must be distinct. Existing database files cannot be group- or world-writable.
- Provider and signing-root bootstrap bytes are parsed by their existing strict parsers before runtime construction. The runtime then performs its persisted identity and audit-chain checks.
- The loader does not read ambient environment variables, fetch network resources, generate signing keys, or enable deployment.

## Explicit limitations

This is a protected local-file bootstrap adapter, not a cloud secret manager, hardware-backed key custody, signed bootstrap distribution, remote immutable audit, or multi-host trust service. Filesystem ownership, mount integrity, ACLs, container isolation, backup policy, and production host configuration remain deployment responsibilities. The loader does not provision credentials or start a service.

## Tests added

- Valid protected bootstrap opens the managed runtime and confirms pinned identities and healthy initial audit chains.
- Unknown config fields are rejected.
- Group/world-writable bootstrap files are rejected.
- Symlinked configuration is rejected.
- Reused provider/signing-root database paths are rejected.

CI for the new commits must be checked before treating this work package as verified.
