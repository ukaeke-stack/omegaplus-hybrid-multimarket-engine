# Incident evidence links to result-poll attempts

Incident event references may use the exact form `result-poll:<poll_id>` to identify one persisted result-poll attempt. The incident detail read API resolves these references only when `OMEGAPLUS_RESULT_POLL_LEDGER_DB` points to an existing compatible ledger.

## Resolution contract

- `resolved`: the exact poll ID exists; a bounded, payload-free evidence summary is returned.
- `not_found`: the configured ledger was readable, but the exact poll ID did not exist.
- `source_not_configured`: no result-poll ledger path was configured.
- `source_unavailable`: the configured ledger was missing or incompatible.
- Other reference schemes are returned as `unsupported` / `unresolved`; no fuzzy lookup or inferred join is attempted.

The resolved summary contains poll identity, provider and fixture IDs, canonical fixture ID, request/response observation times, result state, collection kind, HTTP status and raw-payload SHA-256 digest. Raw response bytes, credentials and provenance JSON are not returned by this resolver.

## Interpretation limits

A resolved reference proves only that an exact poll-attempt row exists in the configured ledger. It does not prove provider publication time, result correctness, canonical fixture approval, or historical point-in-time training eligibility. Poll receipt timestamps remain local observations. The resolver is read-only and does not create either database or write cross-ledger links.

Incident event evidence references remain append-only strings. This additive read projection does not rewrite old events or migrate either ledger.
