# WP53 — Exact Provider Response Capture Envelope

## Problem found during integration review
The WP52 adapter initially consumed parsed JSON only. That is sufficient for discovery, but not for the existing observation ledger: the ledger requires the exact response bytes, status, and source record mapping. Re-serializing parsed JSON would alter the original representation and would not be byte-preserving evidence.

## Changes
- Added immutable `ProviderJSONResponse` containing parsed payload, exact raw response bytes, HTTP status, and filtered response headers.
- Kept `fetch_https_json` backward-compatible by returning parsed JSON by default; callers explicitly request the evidence envelope.
- Snapshot parsing now receives the envelope and must preserve its exact raw bytes and HTTP status in `ProviderObservationBatch`.
- Adapter rejects parsers that substitute bytes, change status, or return parsed JSON without a raw evidence envelope.
- Added regression tests for exact-byte preservation and status consistency.

## Security and evidence boundaries
Sensitive response headers such as cookies and authorization headers are excluded from retained metadata. Request credentials are never written to the observation envelope. Response bodies remain subject to the existing size limit and JSON validation. Existing scheduler authorization, candidate review, provider allowlist, capture rights, timestamp checks, and ledger validation remain required.

## Validation
CI must pass before WP53 is considered complete. No provider endpoint, credential, approval, rights grant, or capture authorization is configured by this work package. No provider is activated and no wagering occurs.
