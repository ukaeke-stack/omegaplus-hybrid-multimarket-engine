# Phase 5 WP34 — Tenant-Isolated Prediction Persistence

## Implemented boundary
- TenantStorageRouter maps each validated account ID to a distinct SQLite database file.
- Filenames use SHA-256 account digests; untrusted account IDs are never path components. Each database also stores an ownership metadata row containing the account ID and digest; an unowned, mismatched, or copied database is rejected.
- File and directory permissions are restricted where the host OS permits.
- Forecast rows, settlements, and verified-settlement audit events share only that account's database file.
- Authorization occurs before open_account(account_id); denied requests do not open tenant storage.
- The API requires a tenant storage router instead of a shared global ledger/report service.
- Legacy unscoped databases are not automatically imported or assigned to accounts. New tenant databases start empty.

## Security and operational limits
- This is application-level database-per-account isolation, not OS/container isolation. The runtime process and storage directory remain trusted.
- SQLite permissions are best-effort. Production requires a private persistent volume, encrypted disks/backups, restrictive service identity, and tested restores.
- Do not mount the legacy shared database into this router. No automatic migration occurs because ownership of historical rows is unproven.
- Multi-process deployment needs tested locking/WAL behavior or a managed database with equivalent tenant enforcement.
- Background forecast and settlement writers must also be constructed with the same account's ledger and audit store. This change routes protected reads and report construction; it does not yet convert every writer/worker to tenant identity.
- A real HTTP server, identity provider/verifier, trusted membership directory, request audit, rate limiting, and end-to-end deployment tests remain required.

## Migration policy
1. Deploy with an empty private tenant storage root.
2. Keep historical shared data unavailable until a reviewed ownership mapping assigns every forecast, settlement, and paired audit event to exactly one account.
3. Verify per-account counts and fingerprints before enabling historical reads.
4. Keep the legacy database read-only and backed up until reconciliation is approved.
