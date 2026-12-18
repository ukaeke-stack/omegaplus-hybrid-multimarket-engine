# WP51 — Provider evidence freshness and expiry controls

## Implemented

- Append-only manual evidence checks for the registered official API documentation URL and terms URL.
- Check outcomes: `verified_unchanged`, `changed`, `unavailable`, and `invalid`.
- Every check records reviewer, notes, exact registered URL, and timezone-aware timestamp.
- Freshness is evaluated against a configurable maximum age (default: 30 days).
- Missing, stale, changed, unavailable, invalid, and future-dated checks fail closed.
- Provider eligibility now requires both documentation and terms checks to be fresh, in addition to existing explicit, time-bounded rights approval and capability gates.
- Candidate status exposes when approval exists but its supporting evidence is not fresh.

## Important boundaries

Checks are manually attested observations; this implementation does not fetch or crawl provider pages and does not independently prove that content is unchanged. A future automated verifier must use permitted access, preserve content fingerprints and response metadata safely, and distinguish fetch failure from a changed document.

Fresh evidence does not renew or extend provider approval. Expired approval remains expired. A changed terms or documentation page blocks eligibility until a reviewer records a new fresh check and separately completes any required rights review. No credentials or provider polling are activated by evidence checks.
