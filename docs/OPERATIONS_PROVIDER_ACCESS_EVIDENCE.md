# Provider account access and capability evidence ledger

## Purpose

This ledger stores explicit observations about a provider's access state for a specific opaque account-scope reference and capability. It is an evidence store, not a provider connector, entitlement oracle, billing system, or legal-rights register.

Each record identifies:
- provider ID;
- opaque account-scope reference (not an API key, password, or raw account credential);
- capability such as fixtures, results, odds, or statistics;
- reported access status;
- observation timestamp and source;
- evidence reference;
- optional validity end;
- optional quota limit and period.

Access statuses are `connected`, `unauthorized`, `rate_limited`, `unavailable`, `not_configured`, `unknown`, and `disabled`. They are observations supplied by an adapter or operator. The store does not perform checks and must not turn a missing record into `connected`.

## Persistence and integrity

`ProviderAccessEvidenceStore` uses SQLite and immutable evidence IDs. Exact replay is idempotent; reusing an evidence ID with different content fails closed. Database triggers reject updates and deletes. Records are account-scoped and can be filtered by provider, account-scope reference, capability, and access status. Pagination is bounded.

Read-only mode requires an existing file-backed database and opens SQLite with `mode=ro`; it does not create missing files or schema. Write attempts are rejected. The store does not retain raw provider responses, access tokens, API keys, passwords, or arbitrary metadata.

## Interpretation boundaries

- `connected` means the evidence source reported a successful access check for the named capability and account scope at the stated observation time. It does not establish continuous availability.
- Quota fields are reported values, not independently verified billing limits.
- A validity end is caller-supplied evidence metadata, not proof that a provider plan will remain active until then.
- Account/API access does not establish contractual data rights, redistribution permission, or licensing compliance. Those require separate review and evidence.
- A record does not establish fixture completeness, result availability timestamps, chronological training eligibility, or prediction readiness.
- No provider request is made by this store; no credentials are needed to use the persistence API.

## Deployment limits

This is a local SQLite persistence primitive. Production account authorization, secret management, multi-instance storage, backup/restore, retention, provider adapters, and a verified entitlement-check workflow remain separate tasks. No live API-Football check or account connection is performed by this implementation.
