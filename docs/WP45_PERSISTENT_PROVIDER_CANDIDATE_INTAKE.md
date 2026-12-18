# WP45 — Persistent provider candidate intake

## Implemented

- Connect injected public-directory/search adapters to the durable provider candidate registry.
- Validate the intake timestamp before searching or writing.
- Deduplicate identical provider identities returned across multiple queries.
- Reject conflicting evidence for the same provider identity before the first write.
- Preflight existing immutable candidate records so changed evidence cannot silently overwrite a prior discovery.
- Persist the complete candidate batch in one `BEGIN IMMEDIATE` SQLite transaction; an identity conflict rolls back every insert.
- Reject duplicate provider identities at the registry batch boundary, including identical duplicates.
- Return inserted versus unchanged counts and stable provider IDs.
- Keep every discovered candidate unreviewed; discovery cannot approve a provider, modify the feed allowlist, or enable polling.

## Trust boundary

Search output is untrusted discovery evidence. A public API page, terms page, or search result does not prove that the user has an API account, commercial-use rights, retention rights, or redistribution rights. Explicit attributable review and current validity bounds remain required before a provider is eligible for live capture. Historical benchmark eligibility has additional snapshot, publication-time, and correction-history requirements.

## Failure behavior

- Invalid timestamps or malformed candidates fail before persistence.
- Conflicting same-provider claims fail before any candidate in that batch is written.
- Existing provider identities are immutable; changed evidence is rejected.
- Concurrent writers cannot cause a partially inserted batch within the single-host SQLite transaction.
- Repeated identical discovery is idempotent and does not create duplicate review events.
- The underlying SQLite registry remains a single-host store. This workflow does not claim distributed transaction semantics or remote immutable audit.

## Not implemented by WP45

No real provider is selected or implicitly trusted. No API credentials are provisioned, no external provider is contacted by this module itself, no training job is launched, and no bookmaker or wagering integration is activated. Provider-specific adapters and rights approval remain separate deployment/review steps.
