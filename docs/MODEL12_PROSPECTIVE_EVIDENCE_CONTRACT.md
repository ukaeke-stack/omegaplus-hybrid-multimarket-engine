# MODEL-12 prospective result evidence contract

## Purpose

This document defines the boundary between prospective provider polling, verified match results, and chronological research eligibility. It is an integration contract, not a claim that the poller is connected to a scheduler or that any collector is enabled.

## Evidence layers

Keep these layers separate:

1. **Transport attempt** — one actual request attempt, with a unique poll ID, request-start time, transport outcome, HTTP status when known, exact response bytes when available, allowlisted headers, and monotonic elapsed duration when valid.
2. **Provider observation** — a successfully parsed response whose provider fixture identity matches the requested provider fixture. Preserve the exact raw-body digest and provider status.
3. **Canonical fixture binding** — a separately reviewed mapping from the provider fixture identity to one canonical match identity. Never infer this mapping solely from team-name similarity or kickoff proximity.
4. **Result verification** — a result payload accepted by the existing verifier and bound to the reviewed canonical fixture. Poll completion alone is not result verification.
5. **Research eligibility** — a stricter decision made by the chronological evaluator. Verification is necessary but not sufficient.

## Timestamp semantics

The following timestamps must not be conflated:

- `request_started_at_utc`: when the request attempt began.
- `response_received_at_utc`: when the response was received, if wall-clock capture succeeded.
- `ledger_append_started_at_utc`: when persistence began; this is not a durable SQLite commit timestamp.
- `first_observed_completed_at_utc`: the first poll observation classified as completed after a prior not-settled observation. This is an upper bound on when completion became observable, not the provider's result-publication time.
- `result_published_at_utc`: a provider-authenticated or otherwise independently evidenced publication timestamp. Do not populate it from poll receipt, ledger append, file download, dataset upload, or first-observed completion.

If a timestamp cannot be captured, retain the attempt as failed evidence with the field null and a stable error code. Do not synthesize or backdate a timestamp.

## State and eligibility rules

A poll attempt may be recorded as transport-failed, malformed, identity-mismatched, unknown, not-settled, or completed. Unknown and failed states must never be promoted to completed by inference.

A completed observation may proceed to result verification only when:

- the provider response is valid under the provider adapter's schema;
- the returned provider fixture ID exactly matches the requested fixture ID;
- a reviewed canonical binding exists and is active for the relevant fixture;
- the raw response bytes and digest are retained;
- the existing result verifier accepts the exact payload and provenance.

A verified result may be considered by research evaluation only when all of the following also hold:

- canonical match identity is unambiguous and deduplicated;
- the result is reconciled against independent evidence or an explicit source-governance policy;
- correction/revision history is retained;
- the prediction's feature cutoff and forecast timestamp are strictly before kickoff;
- the evaluator can establish that every training feature was available at the forecast cutoff;
- the canonical match is assigned to a predeclared chronological fold;
- the fold is not selected or changed after inspecting its outcomes.

If publication time is unavailable, the record may support result verification or descriptive historical coverage, but it must not be represented as proof of historical result availability at a specific time. It cannot by itself resolve MODEL-12's strict historical chronology requirement.

## Integration requirements

- The scheduled worker must be explicitly opted in; default configuration is disabled.
- A worker must poll only provider fixture IDs that have passed the canonical-binding review.
- Each network attempt receives a distinct poll ID. Retries are separate evidence, not overwrites.
- Persist transport, HTTP, parse, identity, and clock-capture failures without treating error bodies as successful result payloads.
- Keep historical backfill tables and prospective polling intervals distinct.
- Do not use a prospective poll to silently rewrite a historical backfill record.
- A lease-loss or maintenance request must prevent new attempts and preserve the outcome of any in-flight attempt.
- No API key, authorization header, cookie, or secret may be stored in the ledger or logs.
- No test may require a live provider request. Use deterministic fake transports and fixed clocks.
- Collector activation, production migration, training, forecast publication, and deployment each remain separate gated decisions.

## Required integration tests

1. Collector disabled by default; no transport call occurs without explicit opt-in.
2. Poll request rejected when no reviewed canonical binding exists.
3. Exact provider fixture ID mismatch is quarantined.
4. Successful, not-settled, completed, unknown, malformed, HTTP-error, network-error, and body-read-error attempts are persisted distinctly.
5. Retries use distinct poll IDs and do not overwrite prior evidence.
6. Response-clock and append-clock failures preserve known evidence but do not create availability intervals.
7. Restart/recovery preserves append-only attempt history and derived observation bounds.
8. Concurrent workers cannot claim the same poll identity or bypass maintenance/lease fences.
9. A verified result with no independently evidenced publication timestamp remains ineligible for strict historical availability claims.
10. Training-fold assignment is caller-predeclared and cannot be inferred from result content.

## Current status

This contract is an implementation checklist for issue #742. It does not assert that the scheduler integration, independent publication-time evidence, fixture completeness, training eligibility, or MODEL-12 training has been completed.
