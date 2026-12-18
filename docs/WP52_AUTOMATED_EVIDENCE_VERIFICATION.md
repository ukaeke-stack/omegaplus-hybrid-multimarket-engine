# WP52 — Automated evidence verification classifier

## Implemented

- Added a deterministic classifier for bounded evidence-probe responses.
- Supports only the exact registered HTTPS URL; unexpected redirects fail closed.
- Accepts HTML, plain text, JSON, and XML response types only.
- Uses SHA-256 content fingerprints to distinguish unchanged from changed evidence.
- A first successful fetch establishes a fingerprint but returns `baseline_required`; it does not claim the content is unchanged.
- HTTP 304 is accepted as unchanged only when a prior fingerprint exists.
- Timeouts, DNS/connection failures, rate limits, HTTP 429, and HTTP 5xx are classified as unavailable.
- Invalid URLs, redirects, response types, and malformed/empty responses are classified as invalid.
- The classifier returns metadata and a fingerprint only; it does not retain response bodies, headers, cookies, credentials, or tokens.

## Deliberate boundary

This is a classifier, not a network crawler. It makes no HTTP requests and does not schedule retries. A future transport must be separately approved, restricted to registered public evidence URLs, honor provider terms and access policies, use bounded timeouts and rate limits, and never bypass authentication, CAPTCHAs, paywalls, robots/access restrictions, or rate limits.

The first observed fingerprint is only a baseline. A reviewer must assess it before it can be used as evidence of unchanged content. Automated verification never renews rights approval, grants API access, enables ingestion, or activates a provider. WP51's manual evidence ledger remains the only current freshness input until a reviewed atomic persistence integration is added.
