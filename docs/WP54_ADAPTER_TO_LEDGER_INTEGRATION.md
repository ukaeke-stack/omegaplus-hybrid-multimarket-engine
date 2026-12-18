# WP54 — HTTPS adapter-to-ledger integration

## Scope

Proves the concrete integration boundary from the scheduled HTTPS JSON adapter's
raw-response envelope through a typed provider snapshot into the append-only
observation ledger. The tests use a deterministic injected transport response;
they do not contact a real provider or imply provider approval.

## Verified invariants

- Exact response bytes, SHA-256 digest, HTTP status, and source record identity
  survive the adapter/parser/capture path.
- The ledger only accepts the capture when provider identity, active allowlist,
  and time-bounded capture authorization agree.
- Sensitive response headers are filtered before persistence.
- A parser that substitutes response bytes is rejected before ledger capture.
- A failed HTTP response propagates as a transport failure and cannot be parsed
  or persisted as successful observation evidence.

## Limitations

This is an integration test using a controlled fake transport envelope, not a
live provider certification. Provider-specific parsers, contractual rights,
credential handling, source timestamp truthfulness, and real transport tests
remain deployment prerequisites. No provider is enabled by this work package.
