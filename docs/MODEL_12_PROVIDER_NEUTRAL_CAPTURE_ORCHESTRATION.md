# MODEL-12 provider-neutral capture orchestration

## Scope

`src/omegaplus_engine/data/capture_orchestration.py` defines an adapter
protocol and a small orchestration boundary around the append-only observation
ledger. It does not implement a network client, provider-specific adapter,
credential handling, scheduler, retries, or background worker.

The provider registry is empty when an orchestrator is constructed. A provider
can be used only after application code explicitly registers an adapter with a
`ProviderCaptureGrant`. There are no built-in providers and no live provider
is approved, configured, connected, or implied by this interface.

## Capture sequence

1. The caller supplies a provider name and a record-level HTTPS request.
2. The orchestrator requires a registered adapter and checks the grant's
   provider name, endpoint host allowlist, permitted purpose, and validity
   window before making a provider call.
3. The adapter returns an unparsed response envelope containing status,
   headers, and raw body bytes.
4. The orchestrator records its receipt timestamp and appends the raw bytes,
   digest, HTTP status, allowlisted response headers, and provider metadata to
   `ObservationLedger`.
5. The observation stores the approval reference, rights-review reference,
   and exact grant validity bounds alongside the captured payload.
6. Only after the append succeeds does the call return a receipt to its caller.
   Parsing is deliberately outside this interface and must happen downstream
   of durable capture.

The ledger continues to discard authorization, cookie, and non-allowlisted
response headers. Authorization provenance is stored as separate structured
columns, never as HTTP headers. Existing databases receive an additive schema
migration; legacy rows retain NULL provenance because it cannot be reconstructed.
Identical retries must carry identical provenance; a retry that conflicts with
the already-recorded grant references or validity bounds is rejected rather
than silently reusing the original observation ID. A failed fetch or failed append produces no successful
capture receipt.

## Authorization boundary

A `ProviderCaptureGrant` requires explicit approval and rights-review
reference identifiers, host and purpose allowlists, and a bounded validity
window. These identifiers are audit pointers only: the code does not inspect,
authenticate, or independently validate the underlying agreement. The
application operator must verify the actual agreement, permitted collection,
retention, redistribution, and use before creating a grant or registering an
adapter. A string reference is not evidence that rights exist.

The interface is provider-neutral; it cannot make an unapproved provider
approved. Test adapters are synthetic fixtures used only to test the contract.
No real provider implementation is included.

## Validation boundary

This interface does not create historical point-in-time evidence. It does not
change the current strict WFD-eligible record count, establish chronological
validation, predictive accuracy, forecasting authorization, or production
readiness. Those statuses remain unchanged until independently supported by
eligible prospective captures, rights evidence, and the required validation.
