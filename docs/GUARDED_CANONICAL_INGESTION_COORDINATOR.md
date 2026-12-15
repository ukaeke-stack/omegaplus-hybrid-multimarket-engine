# Guarded canonical ingestion coordinator

`ingest_registered_source` is the shared permission boundary for provider adapters. It checks the registry entry before invoking an adapter, requires the adapter to return canonical-match-v2 rows, and rejects any row whose `source` differs from the registered source ID.

The coordinator validates the complete batch before publishing. It rejects empty batches, duplicate match IDs, wrong record types, source identity mismatches, adapter failures and naive ingestion timestamps. It writes an immutable canonical CSV snapshot and a JSON audit report containing source identity, purpose, row count, stable canonical digest and approval flags. Existing outputs are never overwritten.

Provider-specific acquisition and parsing remain separate. This increment does not add speculative Football-Data.co.uk or Open-matchday adapters and does not enable any provider. Those sources remain in the registry pending identity, format, coverage and terms review.

The coordinator's `purpose` defaults to `research`. Training and commercial workflows must explicitly request their respective purposes and therefore pass their independent registry approval gates. The adapter callback must itself use the appropriate provider-specific parser and provenance checks.
